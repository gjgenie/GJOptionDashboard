from datetime import datetime
from decimal import Decimal
import pytest
from weekly_strangle.service import entry_from_chain, get_settings, trigger, calculate


def chain():
    return {'spotPrice':25935,'lotsize':65,'optionchaindata':[
        {'Strikes':25350,'CallLTP':1,'PutLTP':60},
        {'Strikes':25400,'CallLTP':1,'PutLTP':86},
        {'Strikes':25900,'CallLTP':390,'PutLTP':207},
        {'Strikes':25950,'CallLTP':339,'PutLTP':250},
        {'Strikes':26450,'CallLTP':160,'PutLTP':1},
        {'Strikes':26500,'CallLTP':146,'PutLTP':1}]}


def test_entry_uses_strict_reference_strikes_and_original_contracts():
    r=entry_from_chain(chain(),Decimal(1))
    assert (r['reference_ce'],r['reference_pe'],r['reference_total'])==(25950,25900,546)
    assert (r['ce_strike'],r['pe_strike'],r['ce_entry'],r['pe_entry'],r['quantity'])==(26500,25400,146,86,65)


def test_thresholds_change_at_three_without_resetting_profit():
    s=get_settings({})
    assert trigger(Decimal('-4000'),datetime(2026,12,2,14,59),s) is None
    assert trigger(Decimal('-4000'),datetime(2026,12,2,15,0),s)=='Stop loss'
    assert trigger(Decimal('3500'),datetime(2026,12,2,15,0),s)=='Target'
    assert trigger(Decimal('3500'),datetime(2026,12,3,9,15),s) is None


def test_unavailable_chains_do_not_create_hypothetical_trades(tmp_path):
    result=calculate({},root=tmp_path)
    assert [t['expiry'] for t in result['entries']]==['2026-12-15','2026-12-22','2026-12-29']
    assert all(t['status']=='Entry data unavailable' and t['result'] is None for t in result['entries'])

def test_october_november_uses_holiday_adjusted_expiries(tmp_path):
    result=calculate({'review_period':'oct_nov'},root=tmp_path)
    assert [(t['entry_date'],t['expiry']) for t in result['entries']]==[
        ('2026-10-06','2026-10-19'),('2026-10-13','2026-10-27'),
        ('2026-10-19','2026-11-03'),('2026-10-27','2026-11-09'),
        ('2026-11-03','2026-11-17'),('2026-11-09','2026-11-23'),
        ('2026-11-17','2026-12-01'),('2026-11-23','2026-12-08')]
    assert all(t['status']=='Entry data unavailable' for t in result['entries'])


def test_invalid_thresholds_and_unverified_expiries_are_rejected():
    with pytest.raises(ValueError):get_settings({'sl_before':5000})
    with pytest.raises(ValueError):get_settings({'expiry_offset':3})


def test_monitor_confirms_exit_only_when_earlier_minutes_are_available(tmp_path):
    import json
    from datetime import date, timedelta
    from weekly_strangle.service import monitor, chain_path, TZ
    moment=datetime(2026,12,1,15,0,tzinfo=TZ);expiry=date(2026,12,15)
    entry=entry_from_chain(chain(),Decimal(1));settings=get_settings({})
    def save(at,ce,pe):
        path=chain_path(at,expiry,tmp_path);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps({'optionchaindata':[{'Strikes':26500,'CallLTP':ce},{'Strikes':25400,'PutLTP':pe}]}))
    save(moment,146,86);save(moment+timedelta(minutes=1),100,80)
    result=monitor(entry,moment,expiry,settings,tmp_path,until=moment+timedelta(minutes=1))
    assert result['status']=='Closed' and result['exit']['reason']=='Target'
    assert result['exit']['pnl']==3380 and result['exit']['verified'] is True
    later=moment+timedelta(minutes=2);save(later,100,80)
    chain_path(moment+timedelta(minutes=1),expiry,tmp_path).unlink()
    result=monitor(entry,moment,expiry,settings,tmp_path,until=later)
    assert result['status']=='Unverified' and result['missing']==1
    assert result['exit']['verified'] is False


def test_preview_fetches_missing_chains_once_and_reuses_them(tmp_path, monkeypatch):
    import json
    from datetime import date, timedelta
    from weekly_strangle import preview_job
    from weekly_strangle.service import TZ
    day=date(2026,12,8);moment=datetime(2026,12,8,15,0,tzinfo=TZ)
    monkeypatch.setattr(preview_job,'ENTRY_DAYS',(day,))
    class FakeClient:
        def __init__(self):self.calls=[]
        def fetch(self,at,symbol,expiry):
            self.calls.append((at,symbol,expiry))
            result=chain()
            if at==moment+timedelta(minutes=1):
                for row in result['optionchaindata']:
                    if row['Strikes']==26500:row['CallLTP']=100
                    if row['Strikes']==25400:row['PutLTP']=80
            return result
    client=FakeClient();updates=[]
    result=preview_job.collect({},tmp_path,client,updates.append,until=moment+timedelta(minutes=1))
    assert result['requests']==2 and result['saved']==2 and len(client.calls)==2
    assert all(path.exists() for path in (preview_job.chain_path(moment,date(2026,12,22),tmp_path),preview_job.chain_path(moment+timedelta(minutes=1),date(2026,12,22),tmp_path)))
    result=preview_job.collect({},tmp_path,client,updates.append,until=moment+timedelta(minutes=1))
    assert result['requests']==0 and len(client.calls)==2


def test_preview_unavailable_prices_remain_unavailable(tmp_path, monkeypatch):
    from datetime import date
    from weekly_strangle import preview_job
    from weekly_strangle.service import TZ
    day=date(2026,12,8);moment=datetime(2026,12,8,15,0,tzinfo=TZ)
    monkeypatch.setattr(preview_job,'ENTRY_DAYS',(day,))
    class EmptyClient:
        def fetch(self,*args):return None
    result=preview_job.collect({},tmp_path,EmptyClient(),lambda x:None,until=moment)
    assert result['requests']==1 and result['saved']==0 and result['unavailable']==1


def test_monitor_stops_at_1515_inclusive(tmp_path):
    import json
    from datetime import date, timedelta
    from weekly_strangle.service import monitor, chain_path, TZ
    moment=datetime(2026,12,1,15,14,tzinfo=TZ);expiry=date(2026,12,15)
    entry=entry_from_chain(chain(),Decimal(1));settings=get_settings({'entry_time':'15:14'})
    for minute in range(2):
        path=chain_path(moment+timedelta(minutes=minute),expiry,tmp_path);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps({'optionchaindata':[{'Strikes':26500,'CallLTP':146},{'Strikes':25400,'PutLTP':86}]}))
    result=monitor(entry,moment,expiry,settings,tmp_path,until=moment+timedelta(minutes=3))
    assert result['status']=='Open' and result['observed']==2 and result['missing']==0
    with pytest.raises(ValueError):get_settings({'entry_time':'15:16'})


def test_preview_job_does_not_fetch_after_1515(tmp_path,monkeypatch):
    from datetime import date,timedelta
    from weekly_strangle import preview_job
    from weekly_strangle.service import TZ
    day=date(2026,12,8);moment=datetime(2026,12,8,15,14,tzinfo=TZ)
    monkeypatch.setattr(preview_job,'ENTRY_DAYS',(day,))
    class FakeClient:
        def __init__(self):self.calls=[]
        def fetch(self,at,symbol,expiry):self.calls.append(at);return chain()
    client=FakeClient()
    result=preview_job.collect({'entry_time':'15:14'},tmp_path,client,lambda _:None,until=moment+timedelta(minutes=3))
    assert result['requests']==2
    assert [at.strftime('%H:%M') for at in client.calls]==['15:14','15:15']


def test_monitor_ignores_only_0915(tmp_path):
    import json
    from datetime import date, timedelta
    from weekly_strangle.service import monitor, chain_path, TZ
    moment=datetime(2026,12,2,9,15,tzinfo=TZ);expiry=date(2026,12,15)
    entry=entry_from_chain(chain(),Decimal(1));settings=get_settings({})
    path=chain_path(moment+timedelta(minutes=1),expiry,tmp_path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps({'optionchaindata':[{'Strikes':26500,'CallLTP':146},{'Strikes':25400,'PutLTP':86}]}))
    result=monitor(entry,moment,expiry,settings,tmp_path,until=moment+timedelta(minutes=1))
    assert result['status']=='Open' and result['observed']==1 and result['missing']==0


def test_static_preview_matches_local_calculation_and_marks_gaps(tmp_path):
    import json
    import shutil
    import subprocess
    from datetime import date, timedelta
    from pathlib import Path
    from weekly_strangle.service import TZ, chain_path
    from weekly_strangle.static_export import snapshot_bundle
    if not shutil.which('node'):
        pytest.skip('Node is required to exercise the browser calculation')
    expiry=date(2026,12,15)
    moment=datetime(2026,12,1,15,0,tzinfo=TZ)
    for offset in (0, 1, 3):
        payload=chain()
        if offset == 3:
            for row in payload['optionchaindata']:
                if row['Strikes']==26500: row['CallLTP']=100
                if row['Strikes']==25400: row['PutLTP']=80
        path=chain_path(moment+timedelta(minutes=offset),expiry,tmp_path)
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(payload))
    inputs={'underlying':'NIFTY','entry_time':'15:00','lots':1,'expiry_offset':2,
            'sl_before':-5000,'target_before':5000,'sl_after':-3000,'target_after':3000}
    js_path=Path(__file__).resolve().parents[1]/'weekly_strangle'/'static_preview.js'
    script='const fs=require("fs"); const data=JSON.parse(fs.readFileSync(0,"utf8")); console.log(JSON.stringify(require(process.argv[1]).calculateSaved(data.settings,data.bundle)))'
    output=subprocess.check_output(['node','-e',script,str(js_path)],input=json.dumps({'settings':inputs,'bundle':snapshot_bundle(tmp_path)}),text=True)
    online=json.loads(output)['entries'];local=calculate(inputs,root=tmp_path)['entries']
    for a,b in zip(online,local):
        assert a['status']==b['status']
        assert a.get('monitor')==b.get('monitor')
        assert a.get('ce_strike')==b.get('ce_strike')
        assert a.get('pe_strike')==b.get('pe_strike')
    assert online[0]['monitor']['missing']==1
    assert not online[0]['monitor']['exit']['verified']
    assert online[1]['status']=='Entry data unavailable'


def test_unsupported_underlying_rejected():
    with pytest.raises(ValueError,match='Only NIFTY'):
        get_settings({'underlying':'BANKNIFTY'})


def test_review_cutoff_tracks_completed_market_minutes():
    from weekly_strangle.service import TZ, review_end
    assert review_end(datetime(2026,12,9,14,22,48,tzinfo=TZ)) == datetime(2026,12,9,14,22,tzinfo=TZ)
    assert review_end(datetime(2026,12,9,16,0,tzinfo=TZ)) == datetime(2026,12,9,15,15,tzinfo=TZ)
    assert review_end(datetime(2026,12,14,9,0,tzinfo=TZ)) == datetime(2026,12,11,15,15,tzinfo=TZ)


def test_public_snapshot_bundle_includes_current_review_day(tmp_path, monkeypatch):
    import json
    from datetime import date
    from weekly_strangle import static_export
    from weekly_strangle.service import TZ, chain_path
    moment=datetime(2026,12,9,10,0,tzinfo=TZ)
    monkeypatch.setattr(static_export,'review_end',lambda: datetime(2026,12,9,15,15,tzinfo=TZ))
    path=chain_path(moment,date(2026,12,22),tmp_path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(chain()))
    bundle=static_export.snapshot_bundle(tmp_path)
    assert f'{int(moment.timestamp())}_2026-12-22' in bundle['chains']
    assert bundle['review_until']=='2026-12-09T15:15:00+05:30'

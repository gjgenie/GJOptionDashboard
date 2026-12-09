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
    assert [t['expiry'] for t in result['entries']]==['2026-12-15','2026-12-22']
    assert all(t['status']=='Entry data unavailable' and t['result'] is None for t in result['entries'])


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

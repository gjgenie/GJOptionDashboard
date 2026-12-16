"""Two-leg selection, contract locking and incomplete-data behavior."""
import json
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from time_machine.prices import enrich
from time_machine.service import calculate


def setup_chain(tmp_path, direction='BUY', missing_exit=False):
    entry=datetime(2026,12,2,10)
    exit_=datetime(2026,12,2,11)
    expiry='2026-12-08'
    calendar=tmp_path/'calendar.csv'
    calendar.write_text(f'date,status,expiry\n2026-12-02,OPEN,{expiry}\n')
    directory=tmp_path/'time_machine_chains';directory.mkdir()
    field='PutLTP' if direction=='BUY' else 'CallLTP'
    # Equal distance from target: pick the nearer strike, regardless of ordering.
    strikes=[25300,25400,25800] if direction=='BUY' else [26300,26200,25800]
    premiums=[30.6,34.6,163]
    for dt,spot,values in [(entry,25800,premiums),(exit_,26000,[40,50,100])]:
        rows=[{'Strikes':k,field:p} for k,p in zip(strikes,values)]
        if missing_exit and dt==exit_:rows=[rows[-1]]
        payload={'spotPrice':spot,'lotsize':65,'optionchaindata':rows}
        stamp=int(dt.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
        (directory/f'NIFTY_{stamp}_{expiry}.json').write_text(json.dumps(payload))
    return {'direction':direction,'entry_time':entry,'exit_time':exit_},calendar,tmp_path/'quotes.csv'


@pytest.mark.parametrize('direction,option,strike',[('BUY','PE','25400'),('SELL','CE','26200')])
def test_hedge_selects_nearest_premium_and_locks_both_contracts(tmp_path,direction,option,strike):
    trade,cal,cache=setup_chain(tmp_path,direction)
    rows,calls=enrich([trade],{},cal,cache_path=cache,position='hedge')
    r=rows[0]
    assert calls==0 and r['status']=='Complete'
    assert r['option_type']==option and r['hedge_strike']==strike
    assert Decimal(r['hedge_target'])==Decimal('32.6')
    assert Decimal(r['option_entry'])==Decimal('128.4')
    assert Decimal(r['option_exit'])==50
    assert Decimal(r['option_points'])==Decimal('78.4')
    assert Decimal(r['short_points'])+Decimal(r['hedge_points'])==Decimal(r['option_points'])
    # Exact exits are reusable even without the exit chain.
    for f in (tmp_path/'time_machine_chains').glob('*.json'):
        if json.loads(f.read_text())['spotPrice']==26000:f.unlink()
    again,_=enrich([trade],{},cal,cache_path=cache,position='hedge')
    assert again[0]['option_points']==r['option_points']


def test_missing_hedge_exit_never_reports_short_only_profit(tmp_path):
    trade,cal,cache=setup_chain(tmp_path,missing_exit=True)
    rows,_=enrich([trade],{},cal,cache_path=cache,position='hedge')
    assert rows[0]['option_points']==''
    assert rows[0]['hedge_exit']==''
    assert rows[0]['short_exit']=='100'
    assert rows[0]['status']=='Original spread contract exit price unavailable'


def test_atm_only_cannot_choose_a_hedge(tmp_path):
    trade,cal,cache=setup_chain(tmp_path)
    for f in (tmp_path/'time_machine_chains').glob('*.json'):f.unlink()
    stamp=int(trade['entry_time'].replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={stamp:{'expiry':'2026-12-08','strike.Strikes':'25800','strike.PutLTP':'163'}}
    rows,calls=enrich([trade],atm,cal,cache_path=cache,position='hedge')
    assert calls==0 and rows[0]['option_points']==''
    assert rows[0]['status']=='Full entry chain unavailable for hedge selection'


@pytest.mark.parametrize('extra,match',[
    ({'pnl_trail':True},'index exits'),
    ({'risk_management':True},'index exits'),
    ({'hedge_pct':0},'Hedge percentage'),
    ({'hedge_pct':'NaN'},'Hedge percentage'),
    ({'start_date':'2026-11-01'},'December 2026 only'),
])
def test_hedge_service_rejects_unsupported_settings(extra,match):
    with pytest.raises(ValueError,match=match):
        calculate({'option_position':'hedge','fetch_missing':False,**extra})

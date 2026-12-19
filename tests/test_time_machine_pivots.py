from datetime import date,datetime,timedelta
from dataclasses import replace
import pytest
from time_machine.strategy import Bar,load_5m,tradingview_comparison_bars,run
from time_machine.pivots import daily_pivots,allows_entry
from time_machine.service import calculate


def session(day,high=120,low=90,close=105,start='09:15',minutes=375):
    first=datetime.fromisoformat(day+'T'+start)
    return [Bar(first+timedelta(minutes=n),100,high,low,close) for n in range(0,minutes,5)]


def test_daily_formula_friday_to_monday_without_lookahead():
    friday=session('2026-12-11');monday=session('2026-12-14',10000,1,5000)
    levels=daily_pivots(friday+monday)
    assert date(2026,12,11) not in levels
    expected={'pivot_source_date':'2026-12-11','pivot_p':105,'pivot_r1':120,'pivot_s1':90}
    assert levels[date(2026,12,14)]==expected
    assert daily_pivots(friday+monday[:1])[date(2026,12,14)]==expected
    assert not allows_entry(expected,'BUY',120)
    assert allows_entry(expected,'BUY',120.01)
    assert not allows_entry(expected,'SELL',90)
    assert allows_entry(expected,'SELL',89.99)
    assert not allows_entry(None,'BUY',1000)


def test_incomplete_and_missing_prior_sessions_do_not_fall_back(tmp_path):
    friday=session('2026-12-11');monday=session('2026-12-14');tuesday=session('2026-12-15')
    assert date(2026,12,15) not in daily_pivots(friday+monday[:-1]+tuesday)
    calendar=tmp_path/'calendar.csv'
    calendar.write_text('date,status,open,close\n2026-12-11,OPEN,09:15,15:30\n2026-12-14,OPEN,09:15,15:30\n2026-12-15,OPEN,09:15,15:30\n')
    assert date(2026,12,15) not in daily_pivots(friday+tuesday,calendar)


def test_special_session_calendar_and_raw_close(tmp_path):
    calendar=tmp_path/'calendar.csv'
    calendar.write_text('date,status,open,close\n2026-11-08,OPEN,14:20,15:40\n2026-11-09,OPEN,09:15,15:30\n')
    sunday=session('2026-11-08',start='14:20',minutes=80)
    sunday[-1]=replace(sunday[-1],close=111)
    levels=daily_pivots(sunday+session('2026-11-09'),calendar)[date(2026,11,9)]
    assert levels['pivot_source_date']=='2026-11-08'
    assert levels['pivot_p']==107


def test_collection_window_is_not_the_index_market_session(tmp_path):
    calendar=tmp_path/'calendar.csv'
    calendar.write_text('date,status,open,close\n2026-01-01,OPEN,09:16,15:16\n2026-01-02,OPEN,09:16,15:16\n')
    levels=daily_pivots(session('2026-01-01')+session('2026-01-02'),calendar)
    assert levels[date(2026,1,2)]['pivot_r1']==120


def test_entry_gate_off_preserves_strategy_and_rejecting_gate_blocks_entries():
    bars=tradingview_comparison_bars(load_5m('data/index_source/NIFTY50_1min_2026-10.csv'))
    original,_=run(bars);allowed,_=run(bars,entry_filter=lambda direction,bar:True)
    blocked,_=run(bars,entry_filter=lambda direction,bar:False)
    assert original and original==allowed and not blocked


def test_pivot_entries_obey_levels_and_date_range_warmup():
    options={'fetch_missing':False,'pivot_filter':True,'start_date':'2026-12-01','end_date':'2026-12-15'}
    result=calculate(options)
    assert result['settings']['pivot_filter'] is True and result['trades']
    for r in result['trades']:
        assert r['pivot_source_date']<r['entry_time'][:10]
        assert allows_entry(r,r['direction'],r['index_entry'])
    single=calculate({**options,'start_date':'2026-12-09','end_date':'2026-12-09'})
    assert single['trades']==[r for r in result['trades'] if r['entry_time'][:10]=='2026-12-09']
    with pytest.raises(ValueError,match='true or false'):calculate({'pivot_filter':'yes'})
    with pytest.raises(ValueError,match='Python'):calculate({'pivot_filter':True,'source':'tradingview'})


def test_prepared_cache_does_not_reuse_pivot_off_for_pivot_on(tmp_path,monkeypatch):
    import json
    import time_machine_server as server
    folder=tmp_path/'site-data';folder.mkdir()
    settings={'source':'python','option_position':'buy','trail':True,'operator':False,'risk_reward':6,'buffer_pct':0.01,'pnl_trail':False,'risk_management':False,'pnl_activation':1000,'pnl_profit_step':500,'pnl_trail_step':500}
    (folder/'prepared-comparisons.json').write_text(json.dumps({'start_date':'2026-12-01','end_date':'2026-12-11','variants':[{'settings':settings,'trades':[]}]}))
    monkeypatch.setattr(server,'ROOT',tmp_path)
    request={'start_date':'2026-12-01','end_date':'2026-12-11'}
    assert server.prepared_backtest(request) is not None
    assert server.prepared_backtest({**request,'pivot_filter':True}) is None

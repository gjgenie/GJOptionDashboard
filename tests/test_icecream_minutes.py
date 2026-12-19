from dataclasses import replace
from datetime import datetime,timedelta
from icecream.strategy import Bar,run


def source():
    bars=[]
    for day in (2,3):
        for i in range(75):
            at=datetime(2026,11,day,9,15)+timedelta(minutes=5*i)
            v=100+i
            minutes=tuple(Bar(at+timedelta(minutes=n),v+n*.3,v+n*.3+.4,v+n*.3-.2,v+n*.3+.2,20) for n in range(5))
            bars.append(Bar(at,v,v+2,v-1,v+1.5,100+i,minutes))
    return bars


def test_signal_uses_completed_five_minute_bar_and_minute_entry():
    trades=run(source(),20,2,20,40,minute_execution=True)
    assert trades
    for t in trades:
        assert t['entry_minute']>=t['signal_candle']+timedelta(minutes=5)
        assert t['entry_minute']<=t['entry_time']<=t['entry_minute']+timedelta(minutes=1)
        assert t['exit_time']>=t['entry_time']
        assert t['exit_minute']<=t['exit_time']<=t['exit_minute']+timedelta(minutes=1)


def test_minute_forced_exit_and_premium_snapshot_adapter():
    calls=[]
    def monitor(pos,bar,at_close):
        moment=bar.start+timedelta(minutes=5)
        assert at_close and moment>pos['entry_time']
        calls.append(moment)
    trades=run(source(),20,2,1000,1000,pnl_exit=monitor,minute_execution=True)
    assert calls and trades
    assert all(t['exit_time'].strftime('%H:%M')=='15:10' for t in trades)
    assert all(t['exit_minute'].strftime('%H:%M')=='15:09' for t in trades)


def test_ambiguous_minute_uses_stop_scenario_and_records_alternative():
    bars=source();first=run(bars,20,2,20,40,minute_execution=True)[0]
    at=first['entry_minute']+timedelta(minutes=1)
    for i,b in enumerate(bars):
        if b.start<=at<b.start+timedelta(minutes=5):
            minutes=tuple(replace(m,open=first['index_entry'],high=first['target']+1,low=first['stop']-1) if m.start==at else m for m in b.minutes)
            bars[i]=replace(b,minutes=minutes)
    t=run(bars,20,2,20,40,minute_execution=True)[0]
    assert t['timing_ambiguous'] and t['exit_reason']=='SL'
    assert t['alternative_exit_reason']=='TP'
    assert t['exit_minute']==at


def test_cache_does_not_return_legacy_for_minute_request(tmp_path,monkeypatch):
    import json,time_machine_server as server
    monkeypatch.setattr(server,'ROOT',tmp_path);(tmp_path/'data').mkdir()
    settings=dict(start_date='2026-01-01',end_date='2026-12-11')
    (tmp_path/'data/icecream_comparisons.json').write_text(json.dumps({'variants':[dict(settings=settings,trades=[])]}))
    assert server.prepared_icecream_backtest(settings) is not None
    assert server.prepared_icecream_backtest({**settings,'minute_execution':True}) is None


def test_minute_same_candle_profit_is_not_replaced_by_zero(tmp_path,monkeypatch):
    import icecream.service as service
    source_path=tmp_path/'data/index_source';source_path.mkdir(parents=True)
    (source_path/'NIFTY50_1min_2025-12.csv').touch()
    for month in range(1,13):(source_path/f'NIFTY50_1min_2026-{month:02}.csv').touch()
    monkeypatch.setattr(service,'ROOT',tmp_path)
    monkeypatch.setattr(service,'load_bars',lambda paths:[])
    at=datetime(2026,12,4,10,1)
    trades=[dict(entry_time=at,exit_time=at,entry_candle=at,exit_candle=at,direction='BUY')]
    def simulate(*args,**kwargs):
        assert kwargs['minute_execution'];return trades
    monkeypatch.setattr(service,'run',simulate)
    def enrich(*args,**kwargs):
        return [dict(entry_time=str(at),entry_candle=str(at),exit_candle=str(at),status='Complete',option_points='7',option_entry='100',option_exit='107',entry_lot_size='65')],0
    monkeypatch.setattr(service,'enrich',enrich)
    row=service.calculate({'minute_execution':True})['trades'][0]
    assert row['option_points']=='7' and row['option_exit']=='107'
    assert not row.get('pnl_approximate')

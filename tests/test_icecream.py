from datetime import datetime,timedelta
from icecream.strategy import Bar, load_bars, run, tick
from icecream.service import calculate
import pytest


def test_tick_rounding():
    assert tick(100.025)==100.05


def test_no_volume_produces_no_cmf_signals():
    start=datetime(2026,11,2,9,15)
    bars=[Bar(start+timedelta(minutes=5*i),100+i,102+i,99+i,101+i,0) for i in range(40)]
    assert run(bars)==[]


def test_load_aggregates_volume(tmp_path):
    p=tmp_path/'data.csv';p.write_text('Timestamp,Open,High,Low,Close,Volume\n'+''.join(f'2026-11-02T09:{15+i:02}:00,100,102,99,101,{i+1}\n' for i in range(5)))
    bars=load_bars([p]);assert len(bars)==1 and bars[0].volume==15


def test_invalid_parameters_rejected():
    with pytest.raises(ValueError):calculate({'stop':0})


def test_breakout_entry_and_target_after_signal():
    bars=[]
    for day in (2,3):
        for i in range(70):
            v=100+i
            bars.append(Bar(datetime(2026,11,day,9,15)+timedelta(minutes=5*i),v,v+2,v-1,v+1.5,100+i))
    trades=run(bars,2,2,20,40)
    assert len(trades)==1
    trade=trades[0]
    assert trade['direction']=='BUY' and trade['signal_candle']<trade['entry_candle']
    assert trade['stop']==trade['index_entry']-20
    assert trade['exit_reason']=='TP' and trade['index_exit']==trade['index_entry']+40


def test_forced_exit_at_1510_and_no_late_entries():
    bars=[]
    for day in (2,3):
        for i in range(75):
            v=100+i
            bars.append(Bar(datetime(2026,11,day,9,15)+timedelta(minutes=5*i),v,v+2,v-1,v+1.5,100+i))
    trades=run(bars,20,2,1000,1000)
    assert trades
    assert all(t['entry_time'].time() < datetime.strptime('15:10','%H:%M').time() for t in trades)
    assert all(t['exit_time'].strftime('%H:%M')=='15:10' and t['exit_reason']=='15:10 exit' for t in trades)


def test_same_candle_snapshot_is_not_a_verified_zero_profit():
    from icecream.service import mark_same_candle_unverified
    rows=[{'entry_candle':'2026-11-03 09:30:00','exit_candle':'2026-11-03 09:30:00','option_entry':'74.15','option_exit':'74.15','option_points':'0','status':'Complete'},
          {'entry_candle':'2026-11-03 09:30:00','exit_candle':'2026-11-03 09:35:00','option_exit':'70','option_points':'-4.15','status':'Complete'}]
    mark_same_candle_unverified(rows)
    assert rows[0]['status']=='Same-candle option P&L unverified'
    assert rows[0]['option_exit']==rows[0]['option_points']==''
    assert rows[1]['status']=='Complete' and rows[1]['option_points']=='-4.15'


def test_pending_breakout_is_cancelled_at_1500():
    start=datetime(2026,11,2,11,55)
    bars=[Bar(start+timedelta(minutes=5*i),100+i,102+i,99+i,101.5+i,100+i) for i in range(37)]
    bars.extend([Bar(datetime(2026,11,2,15,0),300,302,299,301.5,200),
                 Bar(datetime(2026,11,2,15,5),300,302,299,301.5,200)])
    assert run(bars,20,100,1000,1000)==[]

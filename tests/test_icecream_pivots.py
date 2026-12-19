from datetime import datetime,timedelta
from dataclasses import replace
import pytest
from icecream.strategy import Bar,run
from icecream.service import calculate


def bars():
    return [Bar(datetime(2026,11,day,9,15)+timedelta(minutes=5*i),100+i,102+i,99+i,101.5+i,100+i) for day in (2,3) for i in range(75)]


def test_optional_filters_off_preserve_strategy():
    source=bars();baseline=run(source,2,2,20,40)
    assert baseline and run(source,2,2,20,40,entry_filter=lambda d,b,p:True)==baseline
    assert run(source,2,2,20,40,entry_filter=lambda d,b,p:False)==[]


def test_rejected_fill_does_not_consume_daily_trade_limit():
    calls=[]
    def gate(direction,bar,price):
        calls.append((bar.start,price));return len(calls)>1
    baseline=run(bars(),1,2,20,40)
    filtered=run(bars(),1,2,20,40,entry_filter=gate)
    assert filtered and len(calls)>1
    assert filtered[0]['entry_candle']>baseline[0]['entry_candle']
    assert filtered[0]['index_entry']==calls[1][1]


def test_premium_exit_uses_minute_event_and_retains_original_entry():
    def premium(pos,bar,at_close):
        moment=bar.start+timedelta(minutes=1)
        if not at_close and moment>pos['entry_time']:
            return dict(exit_time=moment,exit_candle=moment,index_exit=None,exit_bar_close=None,pnl_locked='500')
    trades=run(bars(),2,2,1000,1000,pnl_exit=premium)
    assert trades and trades[0]['exit_reason']=='P&L TSL'
    assert trades[0]['exit_time']==trades[0]['entry_time']+timedelta(minutes=1)
    assert trades[0]['index_exit'] is None and trades[0]['pnl_locked']=='500'


def test_known_open_gap_exit_precedes_later_premium_check():
    source=bars();baseline=run(source,1,2,20,40)[0]
    i=next(i for i,b in enumerate(source) if b.start==baseline['entry_candle'])+1
    source[i]=replace(source[i],open=baseline['stop']-5)
    seen=[]
    def monitor(pos,bar,at_close):seen.append(pos['entry_time'])
    trades=run(source,1,2,20,40,pnl_exit=monitor)
    assert trades[0]['exit_reason']=='SL' and trades[0]['index_exit']==baseline['stop']-5
    # An entry-bar initialization may occur, but the gap's later minutes cannot win.
    assert trades[0]['exit_time']==source[i].start+timedelta(minutes=5)


def test_pivot_fill_price_and_validation():
    result=calculate({'start_date':'2026-12-01','end_date':'2026-12-04','pivot_filter':True,'fetch_missing':False})
    assert result['trades'] and result['settings']['pivot_filter']
    for r in result['trades']:
        assert r['pivot_source_date']<r['entry_time'][:10]
        assert r['index_entry']>r['pivot_r1'] if r['direction']=='BUY' else r['index_entry']<r['pivot_s1']
    for settings in [{'pivot_filter':'on'},{'pnl_trail':'yes'},{'pnl_activation':0},{'pnl_profit_step':'NaN'}]:
        with pytest.raises(ValueError):calculate(settings)


def test_prepared_cache_cannot_substitute_pivot_or_premium_off(tmp_path,monkeypatch):
    import json
    import time_machine_server as server
    monkeypatch.setattr(server,'ROOT',tmp_path);(tmp_path/'data').mkdir()
    settings=dict(start_date='2026-01-01',end_date='2026-12-11',max_trades=20,buffer=2,stop=80,target=80,option_position='buy')
    (tmp_path/'data/icecream_comparisons.json').write_text(json.dumps({'variants':[{'settings':settings,'trades':[]}]}))
    assert server.prepared_icecream_backtest(settings) is not None
    assert server.prepared_icecream_backtest({**settings,'pivot_filter':True}) is None
    assert server.prepared_icecream_backtest({**settings,'pnl_trail':True}) is None


def test_no_premium_monitoring_before_entry_snapshot():
    calls=[]
    def monitor(pos,bar,at_close):
        moment=bar.start+timedelta(minutes=5 if at_close else 1)
        assert moment>pos['entry_time']
        calls.append(moment)
    run(bars(),2,2,20,40,pnl_exit=monitor)
    assert calls


def test_additional_pivot_cache_preserves_baseline(tmp_path,monkeypatch):
    import json
    import time_machine_server as server
    monkeypatch.setattr(server,'ROOT',tmp_path);(tmp_path/'data').mkdir()
    settings=dict(start_date='2026-01-01',end_date='2026-12-11',max_trades=20,buffer=2,stop=80,target=80,option_position='buy')
    baseline=dict(settings=settings,trades=[],warning='',incomplete_option_prices=0)
    pivot=dict(baseline,settings={**settings,'pivot_filter':True,'pnl_trail':True,'pnl_activation':2000,'pnl_profit_step':500,'pnl_trail_step':500})
    (tmp_path/'data/icecream_comparisons.json').write_text(json.dumps(dict(total=1,completed=1,variants=[baseline])))
    (tmp_path/'data/icecream_pivot_comparisons.json').write_text(json.dumps(dict(total=1,completed=1,variants=[pivot])))
    merged=server.icecream_saved_comparisons()
    assert merged['total']==merged['completed']==2
    assert merged['variants'][0]==baseline
    assert server.prepared_icecream_backtest(pivot['settings'])['settings']['pnl_trail']
    assert not server.prepared_icecream_backtest(settings)['settings'].get('pivot_filter',False)


def test_export_preserves_baseline_and_requires_complete_checkpoint(tmp_path,monkeypatch):
    import json
    import icecream.export as exporter
    from icecream.prepare import VERSION,jobs_for
    monkeypatch.setattr(exporter,'ROOT',tmp_path)
    for folder in ('data','site-data','icecream'):(tmp_path/folder).mkdir()
    (tmp_path/'icecream/index.html').write_text("const publishedMode=false; const url='site-data/icecream-comparisons.json';")
    variants=[dict(settings=s,trades=[]) for s in jobs_for('2026-01-01','2026-12-11')]
    baseline=dict(version=VERSION,total=len(variants),completed=len(variants),variants=variants)
    (tmp_path/'data/icecream_comparisons.json').write_text(json.dumps(baseline))
    extra=tmp_path/'data/icecream_pivot_comparisons.json'
    extra.write_text(json.dumps(dict(total=1,completed=0,variants=[])))
    with pytest.raises(ValueError,match='incomplete'):exporter.main()
    pivot=dict(settings={**variants[0]['settings'],'pivot_filter':True},trades=[])
    extra.write_text(json.dumps(dict(total=1,completed=1,variants=[pivot])))
    exporter.main()
    saved=json.loads((tmp_path/'site-data/icecream-comparisons.json').read_text())
    assert saved['variants'][:-1]==variants and saved['variants'][-1]==pivot
    assert 'const publishedMode=true;' in (tmp_path/'icecream.html').read_text()


def test_unverified_path_is_not_hidden_by_same_candle_zero(tmp_path,monkeypatch):
    import icecream.service as service
    source=tmp_path/'data/index_source';source.mkdir(parents=True)
    (source/'NIFTY50_1min_2025-12.csv').touch()
    for month in range(1,13):(source/f'NIFTY50_1min_2026-{month:02}.csv').touch()
    monkeypatch.setattr(service,'ROOT',tmp_path)
    monkeypatch.setattr(service,'load_bars',lambda paths:[])
    first=dict(direction='BUY',entry_time=datetime(2026,12,1,10,5),exit_time=datetime(2026,12,1,10,10),entry_candle=datetime(2026,12,1,10),exit_candle=datetime(2026,12,1,10,5),_pnl_error='Missing original-contract snapshot')
    second=dict(direction='BUY',entry_time=datetime(2026,12,1,11,5),exit_time=datetime(2026,12,1,11,5),entry_candle=datetime(2026,12,1,11),exit_candle=datetime(2026,12,1,11))
    monkeypatch.setattr(service,'run',lambda *args,**kwargs:[first,second])
    def enrich(trades,*args,**kwargs):
        rows=[]
        for t in trades:
            row={k:v.isoformat(' ') if isinstance(v,datetime) else v for k,v in t.items()}
            row.update(status='Complete',option_entry='100',option_exit='110',option_points='10',entry_lot_size='65')
            rows.append(row)
        return rows,0
    monkeypatch.setattr(service,'enrich',enrich)
    result=service.calculate({'pnl_trail':True,'fetch_missing':False})
    assert result['incomplete_option_prices']==2
    for row in result['trades']:
        assert row['status'].startswith('P&L TSL unverified')
        assert row['option_points']=='' and not row['pnl_approximate']

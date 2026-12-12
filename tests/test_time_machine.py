from datetime import datetime
from pathlib import Path
import csv, sys
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from time_machine.prices import enrich
from time_machine.strategy import load_5m


def test_locks_strike_and_fetches_original_contract(tmp_path):
    cal=tmp_path/'calendar.csv'
    cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    entry=datetime(2026,11,20,10,0);exit_=datetime(2026,11,20,10,5)
    ts=lambda x:int(x.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={ts(entry):{'expiry':'2026-11-23','strike.Strikes':'25000','strike.CallLTP':'100'},ts(exit_):{'expiry':'2026-11-23','strike.Strikes':'25050','strike.CallLTP':'999'}}
    trade={'direction':'BUY','entry_time':entry,'exit_time':exit_}
    no_api,_=enrich([trade],atm,cal)
    assert no_api[0]['option_entry']=='100' and no_api[0]['option_exit']==''
    class Client:
        def fetch(self,dt,symbol,expiry): return {'optionchaindata':[{'Strikes':25000,'CallLTP':150},{'Strikes':25050,'CallLTP':999}]}
    result,count=enrich([trade],atm,cal,Client())
    assert count==1 and result[0]['option_exit']=='150' and result[0]['option_points']=='50'


def test_option_selling_uses_opposite_type_and_locks_contract(tmp_path):
    cal=tmp_path/'calendar.csv';cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    entry=datetime(2026,11,20,10);exit_=datetime(2026,11,20,10,5)
    ts=lambda x:int(x.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={ts(entry):{'expiry':'2026-11-23','strike.Strikes':'25000','strike.CallLTP':'120','strike.PutLTP':'100'},ts(exit_):{'expiry':'2026-11-23','strike.Strikes':'25050','strike.CallLTP':'999','strike.PutLTP':'999'}}
    class Client:
        def fetch(self,*args):return {'optionchaindata':[{'Strikes':25000,'CallLTP':150,'PutLTP':70},{'Strikes':25050,'CallLTP':999,'PutLTP':999}]}
    trades=[{'direction':'BUY','entry_time':entry,'exit_time':exit_},{'direction':'SELL','entry_time':entry,'exit_time':exit_}]
    rows,calls=enrich(trades,atm,cal,Client(),position='sell')
    assert calls==1
    assert [(r['option_type'],r['entry_strike'],r['option_exit'],r['option_points']) for r in rows]==[('PE','25000','70','30'),('CE','25000','150','-30')]


def test_aggregate_and_reject_incomplete_candles(tmp_path):
    import pytest
    path=tmp_path/'source.csv'
    rows=['Timestamp,Open,High,Low,Close']
    for i in range(5):rows.append(f'2026-11-20T09:{15+i}:00,{100+i},{102+i},{99+i},{101+i}')
    path.write_text('\n'.join(rows))
    b=load_5m(path)[0]
    assert (b.open,b.high,b.low,b.close)==(100,106,99,105)
    path.write_text('\n'.join(rows[:-1]))
    with pytest.raises(ValueError,match='Incomplete'):load_5m(path)


def test_exit_cache_reuses_exact_quote_without_network(tmp_path):
    cal=tmp_path/'calendar.csv'; cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    entry=datetime(2026,11,20,10);exit_=datetime(2026,11,20,10,5)
    ts=lambda x:int(x.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={ts(entry):{'expiry':'2026-11-23','strike.Strikes':'25000','strike.PutLTP':'0'}}
    cache=tmp_path/'quotes.csv'; cache.write_text(f'requested_timestamp,expiry,strike,option_type,price,provenance\n{ts(exit_)},2026-11-23,25000,PE,17.5,test\n')
    out,calls=enrich([{'direction':'SELL','entry_time':entry,'exit_time':exit_}],atm,cal,cache_path=cache)
    assert calls==0 and out[0]['option_entry']=='0' and out[0]['option_exit']=='17.5'


def test_full_chain_is_saved_and_reused_for_entries_and_other_strikes(tmp_path):
    cal=tmp_path/'calendar.csv'; cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    entry=datetime(2026,11,20,10); exit_=datetime(2026,11,20,10,5)
    cache=tmp_path/'quotes.csv'
    class Client:
        def __init__(self): self.count=0
        def fetch(self,dt,symbol,expiry):
            self.count+=1
            return {'spotPrice':25000,'optionchaindata':[{'Strikes':25000,'CallLTP':100,'PutLTP':101},{'Strikes':25050,'CallLTP':50,'PutLTP':150}]}
    client=Client(); trade={'direction':'BUY','entry_time':entry,'exit_time':exit_}
    first,calls=enrich([trade],{},cal,client,cache)
    assert calls==2 and client.count==2 and first[0]['option_entry']=='100' and first[0]['option_exit']=='100'
    class NoNetwork:
        def fetch(self,*args): raise AssertionError('Already saved chain must not be fetched again')
    second,calls=enrich([trade],{},cal,NoNetwork(),cache)
    assert calls==0 and second[0]['status']=='Complete'
    # A different entry strike can reuse the full exit chain even when its
    # individual exit quote was never cached.
    timestamp=int(entry.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={timestamp:{'expiry':'2026-11-23','strike.Strikes':'25050','strike.CallLTP':'45'}}
    third,calls=enrich([trade],atm,cal,NoNetwork(),cache)
    assert calls==0 and third[0]['option_exit']=='50'


def test_fixed_limit_fill_and_gap_behavior():
    from time_machine.strategy import Bar, fixed_target_fill
    b=Bar(datetime(2026,11,20,10),100,110,90,101)
    assert fixed_target_fill(b,'BUY',105)==105
    assert fixed_target_fill(b,'SELL',95)==95
    assert fixed_target_fill(b,'BUY',111) is None
    above=Bar(datetime(2026,11,20,10),108,110,107,109)
    assert fixed_target_fill(above,'BUY',105)==108
    below=Bar(datetime(2026,11,20,10),92,94,90,91)
    assert fixed_target_fill(below,'SELL',95)==92


def test_backtest_settings_change_fixed_targets():
    from time_machine.strategy import load_5m, run
    bars=load_5m('data/index_source/NIFTY50_1min_2026-11.csv')
    fixed_one,_=run(bars,trail=False,risk_reward=1)
    fixed_two,_=run(bars,trail=False,risk_reward=2)
    trailing_one,_=run(bars,trail=True,risk_reward=1)
    trailing_two,_=run(bars,trail=True,risk_reward=2)
    assert sum(t['exit_reason']=='TP' for t in fixed_one) != sum(t['exit_reason']=='TP' for t in fixed_two)
    assert [(t['entry_time'],t['exit_time'],t['exit_reason']) for t in trailing_one]==[(t['entry_time'],t['exit_time'],t['exit_reason']) for t in trailing_two]
    assert all(t['exit_time_quality']=='5m bar-close proxy for intrabar target' for t in fixed_one if t['exit_reason']=='TP')


def test_date_range_filters_after_strategy_calculation():
    import pytest
    from time_machine.service import calculate
    all_rows=calculate({'fetch_missing':False,'start_date':'2026-11-01','end_date':'2026-11-30'})
    selected=calculate({'fetch_missing':False,'start_date':'2026-11-04','end_date':'2026-11-05'})
    expected=[r for r in all_rows['trades'] if '2026-11-04' <= r['entry_time'][:10] <= '2026-11-05']
    assert [(r['entry_time'],r['reference_candle']) for r in selected['trades']]==[(r['entry_time'],r['reference_candle']) for r in expected]
    default=calculate({'fetch_missing':False})
    from datetime import date
    assert default['settings']['start_date']=='2026-01-01'
    assert date.fromisoformat(default['settings']['end_date']) >= date(2026,12,4)
    with pytest.raises(ValueError,match='Start date'):
        calculate({'fetch_missing':False,'start_date':'2026-11-05','end_date':'2026-11-04'})

def test_september_chart_entry_candles_use_adjusted_cycle():
    from time_machine.service import calculate
    result=calculate({'fetch_missing':False,'start_date':'2026-09-01','end_date':'2026-09-01'})
    assert [(row['direction'],row['entry_candle'][11:16]) for row in result['trades']]==[('BUY','10:30'),('SELL','13:10')]


def test_november_four_chart_comparison():
    from time_machine.strategy import load_5m, run, tradingview_comparison_bars
    raw=load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv')
    bars=tradingview_comparison_bars(raw)
    assert sum(b.start.date().isoformat()=='2026-11-03' for b in raw)-sum(b.start.date().isoformat()=='2026-11-03' for b in bars)==3
    trades,refs=run(bars)
    assert [r['time'] for r in refs if r['time'].startswith('2026-11-04')]==['2026-11-04T11:30:00','2026-11-04T14:15:00']
    short=next(t for t in trades if t['entry_candle']==datetime(2026,11,4,11,55))
    assert short['direction']=='SELL' and short['index_entry']==23763.5
    assert short['exit_candle']==datetime(2026,11,4,13,5) and short['exit_reason']=='SL'


def test_november_25_chart_comparison():
    from time_machine.strategy import load_5m, run, tradingview_comparison_bars
    raw=load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv')
    trades,refs=run(tradingview_comparison_bars(raw))
    assert [r['time'] for r in refs if r['time'].startswith('2026-11-25')]==['2026-11-25T09:35:00','2026-11-25T12:20:00']
    actual=[(t['direction'],t['entry_candle'].strftime('%H:%M'),t['exit_candle'].strftime('%H:%M'),t['exit_reason']) for t in trades if t['entry_candle'].date().isoformat()=='2026-11-25']
    assert actual==[('SELL','10:10','10:15','SL'),('BUY','10:30','12:20','Cycle Reset'),('SELL','12:30','13:40','Trail SL')]


def test_december_3_and_4_chart_trade_times():
    from time_machine.strategy import load_5m,run,tradingview_comparison_bars
    raw=sum((load_5m(f'data/index_source/NIFTY50_1min_2026-{month}.csv') for month in ('10','11','12')),[])
    trades,_=run(tradingview_comparison_bars(raw))
    actual=[(t['entry_candle'].strftime('%Y-%m-%d %H:%M'),t['direction'],t['exit_candle'].strftime('%H:%M'),t['exit_reason']) for t in trades if '2026-12-03'<=str(t['entry_candle'].date())<='2026-12-04']
    assert actual==[('2026-12-03 11:45','SELL','13:25','Trail SL'),('2026-12-04 11:30','BUY','12:05','SL'),('2026-12-04 12:25','SELL','13:45','Cycle Reset'),('2026-12-04 14:25','SELL','14:50','Universal Time Exit')]


def test_operator_mode_uses_confirmed_prior_divergence_state():
    from time_machine.strategy import load_5m,run,operator_states,tradingview_comparison_bars
    bars=tradingview_comparison_bars(load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv')+load_5m('data/index_source/NIFTY50_1min_2026-12.csv'))
    states=operator_states(bars)
    assert states[:500]==operator_states(bars[:500])
    assert 'Buy on Dip' in states and 'Sell on Rise' in states
    trades,_=run(bars,operator=True)
    times={bar.start:i for i,bar in enumerate(bars)}
    assert trades
    for trade in trades:
        assert states[times[trade['entry_candle']]]==('Buy on Dip' if trade['direction']=='BUY' else 'Sell on Rise')


def test_tradingview_import_pairs_fills_and_uses_candle_close(tmp_path):
    import pytest
    from time_machine.tradingview import load_tradingview
    path=tmp_path/'tv.csv'
    path.write_text('Trade number,Type,Date and time,Signal,Price\n1,Exit long,2026-12-01 12:40,Trail SL,25940\n1,Entry long,2026-12-01 12:15,BUY,25979.35\n')
    trade=load_tradingview(path)[0]
    assert trade['direction']=='BUY' and trade['index_entry']==25979.35
    assert trade['entry_candle']==datetime(2026,12,1,12,15) and trade['entry_time']==datetime(2026,12,1,12,20)
    assert trade['exit_candle']==datetime(2026,12,1,12,40) and trade['exit_time']==datetime(2026,12,1,12,45)
    path.write_text('Trade number,Type,Date and time,Signal,Price\n1,Entry long,2026-12-01 12:15,BUY,25979.35\n')
    with pytest.raises(ValueError,match='Incomplete'):load_tradingview(path)


def test_history_collector_resumes_and_never_replaces_saved_rows(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from zoneinfo import ZoneInfo
    import collect_history
    config={'storage':{'output_directory':str(tmp_path)},'market':{'symbol':'NIFTY'},'options':{'strike_mode':'ATM'}}
    start=datetime(2026,9,1,9,15,tzinfo=ZoneInfo('Asia/Kolkata'));expiry=date(2026,9,1)
    items=[(start+timedelta(minutes=i),expiry) for i in range(4)]
    calls=[]
    def fake_fetch(config,item,cancel_event):
        dt,exp=item;calls.append(dt)
        if dt.minute==17:return None
        return {'symbol':'NIFTY','date':str(dt.date()),'time':str(dt.time()),'requested_timestamp':str(int(dt.timestamp())),'expiry':str(exp),'strike.Strikes':'25000','is_atm':'True','snapshot_row_count':'1'}
    monkeypatch.setattr(collect_history,'fetch_snapshot',fake_fetch)
    monkeypatch.chdir(tmp_path)
    first=collect_history.collect(config,items,workers=2)
    assert first['saved']==3 and first['missing']==1 and len(calls)==4
    calls.clear();second=collect_history.collect(config,items,workers=1)
    assert second['saved']==0 and second['missing']==1 and len(calls)==1 and calls[0].minute==17
    rows=collect_history.read(collect_history.path_for(config,start,'NIFTY'))
    assert len(rows)==3 and len({r['requested_timestamp'] for r in rows})==3


def test_rate_limit_retry_after_survives_stopped_run(tmp_path, monkeypatch):
    import threading
    import pytest
    from datetime import date
    from zoneinfo import ZoneInfo
    import opstra_client
    monkeypatch.chdir(tmp_path)
    config={'provider':{'authorized_access_verified':True,'collection_enabled':True,'base_url':'https://example.test','endpoint':'/{timestamp}&{symbol}&{expiry}'},'api':{'max_retries':0,'request_interval_seconds':1,'timeout_seconds':1}}
    class Response:
        status_code=429;content=b'';headers={'Retry-After':'120'}
    client=opstra_client.Client(config)
    monkeypatch.setattr(client.session,'get',lambda *a,**k:Response())
    with pytest.raises(opstra_client.StopCollection,match='Persistent HTTP 429'):
        client.fetch(datetime(2026,9,1,10,tzinfo=ZoneInfo('Asia/Kolkata')),'NIFTY',date(2026,9,1))
    assert opstra_client.rate_limit_remaining()>100
    cancel=threading.Event();cancel.set()
    with pytest.raises(opstra_client.StopCollection,match='cancelled'):
        opstra_client.Client(config,cancel_event=cancel).fetch(datetime(2026,9,1,10,tzinfo=ZoneInfo('Asia/Kolkata')),'NIFTY',date(2026,9,1))


def test_pnl_trailing_steps_for_buy_and_sell(tmp_path):
    from datetime import date, timedelta
    from decimal import Decimal
    from time_machine.pnl_trail import PnlTrail
    from time_machine.strategy import Bar
    cal=tmp_path/'calendar.csv';cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    start=datetime(2026,11,20,10); ts=lambda d:int(d.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    for position,premiums in [('buy',[100,120,140,110]),('sell',[100,80,60,90])]:
        atm={}
        for minute,premium in enumerate(premiums):
            atm[ts(start+timedelta(minutes=minute))]={'expiry':'2026-11-23','strike.Strikes':'25000','meta.lotsize':'50','strike.CallLTP':str(premium),'strike.PutLTP':str(premium)}
        tracker=PnlTrail(atm,cal,tmp_path/'quotes.csv',position,Decimal(1000),Decimal(1000),Decimal(1000),date(2026,11,20),date(2026,11,20))
        pos={'entry_time':start,'direction':'BUY'};bar=Bar(start,1,1,1,1)
        event=tracker(pos,bar,False)
        assert event['exit_time']==start+timedelta(minutes=3)
        assert event['exit_reason']=='P&L TSL' and event['pnl_locked']=='1000'


def test_pnl_trailing_missing_minute_never_invents_exit(tmp_path):
    from datetime import date, timedelta
    from decimal import Decimal
    from time_machine.pnl_trail import PnlTrail
    from time_machine.strategy import Bar
    cal=tmp_path/'calendar.csv';cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    start=datetime(2026,11,20,10); ts=lambda d:int(d.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={ts(start):{'expiry':'2026-11-23','strike.Strikes':'25000','meta.lotsize':'50','strike.CallLTP':'100'},ts(start+timedelta(minutes=2)):{'expiry':'2026-11-23','strike.Strikes':'25000','strike.CallLTP':'130'}}
    tracker=PnlTrail(atm,cal,tmp_path/'quotes.csv','buy',Decimal(1000),Decimal(1000),Decimal(1000),date(2026,11,20),date(2026,11,20))
    pos={'entry_time':start,'direction':'BUY'}
    assert tracker(pos,Bar(start,1,1,1,1),False) is None
    assert '10:01' in pos['_pnl_error']


def test_pnl_trailing_first_level_and_original_contract(tmp_path):
    from datetime import date, timedelta
    from decimal import Decimal
    from time_machine.pnl_trail import PnlTrail
    from time_machine.strategy import Bar
    cal=tmp_path/'calendar.csv';cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    start=datetime(2026,11,20,10);ts=lambda d:int(d.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    atm={ts(start):{'expiry':'2026-11-23','strike.Strikes':'25000','meta.lotsize':'50','strike.CallLTP':'100'},ts(start+timedelta(minutes=1)):{'expiry':'2026-11-23','strike.Strikes':'25000','strike.CallLTP':'120'},ts(start+timedelta(minutes=2)):{'expiry':'2026-11-23','strike.Strikes':'25050','strike.CallLTP':'999'}}
    cache=tmp_path/'quotes.csv';cache.write_text(f'requested_timestamp,expiry,strike,option_type,price,provenance\n{ts(start+timedelta(minutes=2))},2026-11-23,25000,CE,99,test\n')
    tracker=PnlTrail(atm,cal,cache,'buy',Decimal(1000),Decimal(1000),Decimal(1000),date(2026,11,20),date(2026,11,20))
    event=tracker({'entry_time':start,'direction':'BUY'},Bar(start,1,1,1,1),False)
    assert event['exit_time']==start+timedelta(minutes=2) and event['pnl_locked']=='0'


def test_pnl_tsl_exit_changes_strategy_trade_during_backtest():
    from datetime import timedelta
    from time_machine.strategy import run, tradingview_comparison_bars
    bars=tradingview_comparison_bars(load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv'))
    def stop_first(pos, bar, at_close):
        if not at_close and pos['entry_time'].date().isoformat()=='2026-11-04':
            return {'exit_time':bar.start+timedelta(minutes=1),'exit_candle':bar.start+timedelta(minutes=1),'exit_reason':'P&L TSL'}
    trades,_=run(bars,pnl_exit=stop_first)
    first=next(t for t in trades if t['entry_time'].date().isoformat()=='2026-11-04')
    assert first['exit_reason']=='P&L TSL'
    assert first['exit_time']==first['entry_time']+timedelta(minutes=1)


def test_pnl_and_index_exit_first_event_and_same_close_precedence():
    from datetime import timedelta
    from time_machine.strategy import run, tradingview_comparison_bars
    bars=tradingview_comparison_bars(load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv'))
    baseline,_=run(bars)
    original=next(t for t in baseline if t['entry_time'].date().isoformat()=='2026-11-04')
    assert original['exit_reason']=='SL'
    def at_index_exit(pos,bar,at_close):
        if at_close and bar.start+timedelta(minutes=5)==original['exit_time']:
            return {'exit_time':original['exit_time'],'exit_candle':bar.start,'exit_reason':'P&L TSL'}
    simultaneous,_=run(bars,pnl_exit=at_index_exit)
    first=next(t for t in simultaneous if t['entry_time']==original['entry_time'])
    assert first['exit_reason']=='SL' and first['exit_time']==original['exit_time']
    def one_minute_earlier(pos,bar,at_close):
        if not at_close and bar.start+timedelta(minutes=5)==original['exit_time']:
            return {'exit_time':original['exit_time']-timedelta(minutes=1),'exit_candle':bar.start,'exit_reason':'P&L TSL'}
    earlier,_=run(bars,pnl_exit=one_minute_earlier)
    first=next(t for t in earlier if t['entry_time']==original['entry_time'])
    assert first['exit_reason']=='P&L TSL' and first['exit_time']==original['exit_time']-timedelta(minutes=1)


def test_index_trail_exit_closes_trade_before_later_pnl_stop():
    from time_machine.strategy import run, tradingview_comparison_bars
    bars=tradingview_comparison_bars(load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv'))
    baseline,_=run(bars)
    original=next(t for t in baseline if t['exit_reason']=='Trail SL')
    def no_earlier_pnl_exit(pos,bar,at_close):
        return None
    result,_=run(bars,pnl_exit=no_earlier_pnl_exit)
    same=next(t for t in result if t['entry_time']==original['entry_time'])
    assert same['exit_reason']=='Trail SL' and same['exit_time']==original['exit_time']


def test_pnl_repeating_steps_and_custom_size(tmp_path):
    from datetime import date, timedelta
    from decimal import Decimal
    from time_machine.pnl_trail import PnlTrail
    from time_machine.strategy import Bar
    cal=tmp_path/'calendar.csv';cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    start=datetime(2026,11,20,10); ts=lambda d:int(d.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    for position,step,prices,locked in [('buy',1000,[100,180,159],3000),('sell',1000,[100,20,41],3000),('buy',500,[100,125,109],500)]:
        atm={ts(start+timedelta(minutes=i)):{'expiry':'2026-11-23','strike.Strikes':'25000','meta.lotsize':'50','strike.CallLTP':str(v),'strike.PutLTP':str(v)} for i,v in enumerate(prices)}
        tracker=PnlTrail(atm,cal,tmp_path/'quotes.csv',position,Decimal(step),Decimal(step),Decimal(step),date(2026,11,20),date(2026,11,20))
        event=tracker({'entry_time':start,'direction':'BUY'},Bar(start,1,1,1,1),False)
        assert event['exit_time']==start+timedelta(minutes=2)
        assert Decimal(event['pnl_locked'])==locked


def test_pnl_step_validation():
    import pytest
    from time_machine.service import calculate
    for step in [0,-1,'NaN','inf']:
        with pytest.raises(ValueError,match='P&L activation'):
            calculate({'pnl_trail':True,'pnl_profit_step':step,'fetch_missing':False})


def test_pnl_activation_and_independent_increments(tmp_path):
    from datetime import date, timedelta
    from decimal import Decimal
    from time_machine.pnl_trail import PnlTrail
    from time_machine.strategy import Bar
    cal=tmp_path/'calendar.csv';cal.write_text('date,status,expiry\n2026-11-20,OPEN,2026-11-23\n')
    start=datetime(2026,11,20,10); ts=lambda d:int(d.replace(tzinfo=ZoneInfo('Asia/Kolkata')).timestamp())
    for position,prices,profit_step,trail_step,locked in [
        ('buy',[100,130,109],500,500,500),
        ('sell',[100,70,91],500,500,500),
        ('buy',[100,135,105],250,100,300),
    ]:
        atm={ts(start+timedelta(minutes=i)):{'expiry':'2026-11-23','strike.Strikes':'25000','meta.lotsize':'50','strike.CallLTP':str(v),'strike.PutLTP':str(v)} for i,v in enumerate(prices)}
        tracker=PnlTrail(atm,cal,tmp_path/'quotes.csv',position,Decimal(1000),Decimal(profit_step),Decimal(trail_step),date(2026,11,20),date(2026,11,20))
        event=tracker({'entry_time':start,'direction':'BUY'},Bar(start,1,1,1,1),False)
        assert event['exit_time']==start+timedelta(minutes=2)
        assert Decimal(event['pnl_locked'])==locked


def test_june_july_august_option_snapshots_are_loaded(tmp_path, monkeypatch):
    from datetime import datetime
    from types import SimpleNamespace
    from time_machine import service
    (tmp_path/'data'/'index_source').mkdir(parents=True)
    (tmp_path/'data'/'index_source'/'NIFTY50_1min_2026-06.csv').touch()
    for month in ('06','07','08'):
        (tmp_path/'data'/f'NIFTY_ATM_2026-{month}.csv').touch()
    loaded=[]
    monkeypatch.setattr(service,'ROOT',tmp_path)
    monkeypatch.setattr(service,'load_5m',lambda _: [SimpleNamespace(start=datetime(2026,6,1,9,15))])
    monkeypatch.setattr(service,'tradingview_comparison_bars',lambda bars:bars)
    monkeypatch.setattr(service,'load_atm',lambda path: loaded.append(path.name) or {})
    monkeypatch.setattr(service,'run',lambda bars,**kwargs:([],[]))
    monkeypatch.setattr(service,'enrich',lambda *args,**kwargs:([],0))
    service.calculate({'start_date':'2026-06-01','end_date':'2026-08-31','fetch_missing':False})
    assert loaded == [f'NIFTY_ATM_2026-{month}.csv' for month in ('06','07','08')]


def test_collected_june_august_expiries_are_in_backtest_calendar():
    import csv
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    with (root/'calendar_jun_aug_2026.csv').open(newline='') as f:
        collected={r['date']:r for r in csv.DictReader(f)}
    with (root/'calendar_backtest.csv').open(newline='') as f:
        backtest={r['date']:r for r in csv.DictReader(f)}
    assert all(backtest.get(day)==row for day,row in collected.items())

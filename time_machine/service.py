"""Backtest service shared by the local page and tests."""
import math
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from pathlib import Path
import yaml
from time_machine.strategy import load_5m, run, tradingview_comparison_bars
from time_machine.prices import load_atm, enrich
from time_machine.tradingview import load_tradingview
from time_machine.pnl_trail import PnlTrail
from time_machine.cycle_risk import CycleRiskMonitor
from time_machine.pivots import daily_pivots, allows_entry
from opstra_client import Client, StopCollection

ROOT = Path(__file__).resolve().parent.parent


def calculate(settings, client_factory=None):
    if not isinstance(settings, dict): raise ValueError('Settings must be an object')
    trail=settings.get('trail', True)
    operator=settings.get('operator', False)
    fetch=settings.get('fetch_missing', True)
    source=settings.get('source','python')
    position=settings.get('option_position','buy')
    pnl_enabled=settings.get('pnl_trail',False)
    risk_enabled=settings.get('risk_management',False)
    pivot_enabled=settings.get('pivot_filter',False)
    if not isinstance(pivot_enabled,bool):raise ValueError('Pivot filter must be true or false')
    if pivot_enabled and source!='python':raise ValueError('Pivot entry filter requires the Python backtest')
    if source not in ('python','tradingview'): raise ValueError('Unknown trade source')
    if position not in ('buy','sell','hedge'): raise ValueError('Unknown option position')
    if position=='hedge' and (pnl_enabled or risk_enabled):
        raise ValueError('Option hedging currently uses index exits; disable P&L TSL and risk management')
    try:
        hedge_pct=Decimal(str(settings.get('hedge_pct',20)))
        if not hedge_pct.is_finite() or not 0<hedge_pct<100:raise ValueError()
    except (ArithmeticError,ValueError,TypeError):
        raise ValueError('Hedge percentage must be greater than 0 and less than 100')
    if not isinstance(trail,bool) or not isinstance(fetch,bool) or not isinstance(operator,bool) or not isinstance(pnl_enabled,bool) or not isinstance(risk_enabled,bool): raise ValueError('Switches must be true or false')
    try:
        pnl_activation=Decimal(str(settings.get('pnl_activation',1000)))
        pnl_profit_step=Decimal(str(settings.get('pnl_profit_step',500)))
        pnl_trail_step=Decimal(str(settings.get('pnl_trail_step',500)))
        if not all(x.is_finite() and 0<x<=1000000000 for x in (pnl_activation,pnl_profit_step,pnl_trail_step)): raise ValueError()
    except (ArithmeticError,ValueError,TypeError): raise ValueError('P&L activation and increments must be positive numbers up to 1,000,000,000')
    if pnl_enabled and source!='python': raise ValueError('P&L TSL requires the Python backtest')
    if risk_enabled and source!='python': raise ValueError('Risk management requires the Python backtest')
    try:
        rr=float(settings.get('risk_reward',6.0));buffer_pct=float(settings.get('buffer_pct',0.01))
    except (TypeError,ValueError): raise ValueError('Risk/reward and entry buffer must be numbers')
    if not math.isfinite(rr) or not 0 < rr <= 100: raise ValueError('Risk/reward must be greater than 0 and at most 100')
    if not math.isfinite(buffer_pct) or not 0 <= buffer_pct <= 1: raise ValueError('Entry buffer must be between 0 and 1 percent')
    bars=[]
    warmup=ROOT/'data/index_source/NIFTY50_1min_2025-12.csv'
    if warmup.exists(): bars.extend(load_5m(warmup))
    for month in ('01','02','03','04','05','06','07','08','09','10','11','12'):
        path=ROOT/f'data/index_source/NIFTY50_1min_2026-{month}.csv'
        if path.exists(): bars.extend(load_5m(path))
    pivots=daily_pivots(bars,ROOT/'calendar_backtest.csv') if pivot_enabled else {}
    bars=tradingview_comparison_bars(bars)
    if not bars: raise ValueError('No index candles available')
    latest=bars[-1].start.date()
    try:
        start=date.fromisoformat(settings.get('start_date') or ('2026-12-01' if position=='hedge' else '2026-01-01'))
        end=date.fromisoformat(settings.get('end_date') or ('2026-12-16' if position=='hedge' else str(max(latest,datetime.now(ZoneInfo('Asia/Kolkata')).date()))))
    except (TypeError, ValueError): raise ValueError('Dates must use YYYY-MM-DD')
    if start>end: raise ValueError('Start date must be on or before end date')
    if position=='hedge' and not date(2026,12,1)<=start<=end<=date(2026,12,16):
        raise ValueError('Option hedging is available for 1–16 December 2026 only')
    atm={}
    for month in ('01','02','03','04','05','06','07','08','09','10','11','12'):
        path=ROOT/f'data/NIFTY_ATM_2026-{month}.csv'
        if path.exists(): atm.update(load_atm(path))
    opts={'cache_path': ROOT/'data/time_machine_option_quotes.csv','position':position}
    if position=='hedge':opts['hedge_pct']=hedge_pct
    client=None; warning=''
    if fetch:
        with open(ROOT/'config.yaml') as f: config=yaml.safe_load(f)
        config['provider']['authorized_access_verified']=True
        config['provider']['collection_enabled']=True
        config['api']['request_interval_seconds']=1
        try:
            client=(client_factory or Client)(config)
        except (OSError,ValueError) as exc:
            warning=f'Opstra session unavailable: {exc}. Showing available saved quotes.'
    tracker=PnlTrail(atm,ROOT/'calendar_backtest.csv',opts['cache_path'],position,pnl_activation,pnl_profit_step,pnl_trail_step,start,end,client) if pnl_enabled or risk_enabled else None
    risk_control=CycleRiskMonitor(tracker,start,end) if risk_enabled else None
    if tracker:
        tracker.enabled=pnl_enabled;tracker.risk_control=risk_control
    if source=='tradingview':
        trades=load_tradingview(ROOT/'data/tradingview_trades.csv');refs=[]
    else:
        entry_filter=(lambda direction,bar:allows_entry(pivots.get(bar.start.date()),direction,bar.close)) if pivot_enabled else None
        trades, refs=run(bars, buffer_pct=buffer_pct, risk_reward=rr, trail=trail, operator=operator,pnl_exit=tracker,risk_control=risk_control,entry_filter=entry_filter)
        if pivot_enabled:
            for trade in trades:trade.update(pivots[trade['entry_time'].date()])
    # Run the full history first: the cycle anchor and position state need prior bars.
    trades=[trade for trade in trades if start <= trade['entry_time'].date() <= end]
    args=(trades, atm, ROOT/'calendar_backtest.csv')
    if tracker and tracker.warning:
        warning=tracker.warning
        client=tracker.client
    try:
        rows, count=enrich(*args,client=client,**opts)
    except StopCollection as exc:
        # Retain successfully cached prices; never invent the unavailable ones.
        warning=f'Could not fetch all option quotes: {exc}. Showing available saved quotes.'
        rows,count=enrich(*args,client=None,**opts)
    if tracker:
        count+=tracker.requests
        uncertain_days=set()
        for row in rows:
            if row.get('_pnl_error'):
                row['status']='P&L TSL unverified: '+row.pop('_pnl_error')
                uncertain_days.add(row['entry_time'][:10])
            elif row['entry_time'][:10] in uncertain_days:
                row['status']='P&L TSL unverified: earlier trade on this day has missing prices'
            if row['entry_time'][:10] in uncertain_days:
                row['option_exit']='';row['option_points']=''
        if any(r['status'].startswith('P&L TSL unverified') for r in rows):
            warning=(warning+' ' if warning else '')+'Some P&L TSL paths have missing one-minute prices; those trades and subsequent signals may be uncertain.'
    if risk_control:
        for row in rows:
            detail=row.pop('_risk_error',None)
            if row['entry_time'][:10] in risk_control.uncertain_days:
                row['status']='Risk management unverified: '+(detail or 'missing option price earlier in the day')
                row['option_exit']='';row['option_points']=''
        if risk_control.uncertain_days:
            warning=(warning+' ' if warning else '')+'Some risk management paths have missing option prices; affected days are unverified.'
    for row in rows:
        for label in ('entry','exit'):
            dt=datetime.fromisoformat(row[label+'_time']).replace(tzinfo=ZoneInfo('Asia/Kolkata'))
            snap=atm.get(int(dt.timestamp()))
            if label=='entry':
                raw_lot=row.get('entry_lot_size','') if position=='hedge' else snap.get('meta.lotsize','') if snap else row.get('entry_lot_size','')
                try:
                    lot=Decimal(str(raw_lot))
                    row['lot_size']=int(lot) if lot.is_finite() and lot>0 and lot==int(lot) else None
                except (ValueError, ArithmeticError):
                    row['lot_size']=None
            index_close=row['index_entry'] if label=='entry' else row['exit_bar_close']
            row[label+'_spot_difference']=str(Decimal(snap['meta.spotPrice'])-Decimal(str(index_close))) if index_close is not None and snap and snap.get('meta.spotPrice') not in ('',None,'-') else ''
    if position=='hedge' and latest<end:
        warning=(warning+' ' if warning else '')+f'Index history ends {latest}; later dates have not been backtested.'
    if pivot_enabled:
        unavailable=sorted({b.start.date() for b in bars if start<=b.start.date()<=end and b.start.date() not in pivots})
        if unavailable:warning=(warning+' ' if warning else '')+f'Pivot filter blocked entries on {len(unavailable)} session(s) with unavailable previous-session data: '+', '.join(map(str,unavailable))+'.'
    completed=sum(r['status']=='Complete' for r in rows)
    return {'settings':{'source':source,'pivot_filter':pivot_enabled,'option_position':position,**({'hedge_pct':float(hedge_pct)} if position=='hedge' else {}),'trail':trail,'operator':operator,'risk_reward':rr,'buffer_pct':buffer_pct,'pnl_trail':pnl_enabled,'pnl_activation':float(pnl_activation),'pnl_profit_step':float(pnl_profit_step),'pnl_trail_step':float(pnl_trail_step),'risk_management':risk_enabled,'start_date':str(start),'end_date':str(end)},
            'candles':len(bars),'reference_candles':len(refs),'trades':rows,
            'complete_option_prices':completed,'incomplete_option_prices':len(rows)-completed,
            'pnl_tsl_exits':sum(r['exit_reason']=='P&L TSL' and r['status']=='Complete' for r in rows),
            'pnl_tsl_unverified':sum(r['status'].startswith('P&L TSL unverified') for r in rows),
            'additional_opstra_requests':count,'warning':warning,
            'target_timing_proxies':sum(r['exit_reason']=='TP' for r in rows)}

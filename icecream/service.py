"""NIFTY Ice Cream backtest with saved or authenticated option quotes."""
from datetime import date
from decimal import Decimal
import math
import yaml
from opstra_client import Client, StopCollection
from time_machine.prices import enrich, load_atm
from time_machine.service import ROOT
from icecream.strategy import load_bars, run
from time_machine.pivots import daily_pivots, allows_entry
from time_machine.pnl_trail import PnlTrail


def apply_same_candle_assumptions(rows):
    """Treat same-candle P&L as zero by request; do not manufacture premiums."""
    for row in rows:
        if row.get('entry_candle') is not None and row.get('entry_candle') == row.get('exit_candle'):
            prior=row.get('snapshot_status',row.get('status',''))
            prefix='Same-candle option P&L unverified'
            if prior.startswith(prefix): prior=prior[len(prefix):].lstrip(': ') or 'Complete'
            if prior.startswith('Same-candle ₹0 assumed'): prior=row.get('snapshot_status','Complete')
            row['snapshot_status']=prior
            row['status']='Same-candle ₹0 assumed' + (': '+prior if prior and prior!='Complete' else '')
            row['pnl_approximate']=True
            row['option_exit']=''
            row['option_points']='0'
    return rows


def calculate(settings):
    if not isinstance(settings,dict): raise ValueError('Settings must be an object')
    try:
        start=date.fromisoformat(settings.get('start_date','2026-01-01')); end=date.fromisoformat(settings.get('end_date','2026-12-11'))
        maximum=int(settings.get('max_trades',20)); buffer=float(settings.get('buffer',2)); stop=float(settings.get('stop',80)); target=float(settings.get('target',80))
    except (TypeError,ValueError): raise ValueError('Invalid date or strategy parameter')
    if start<date(2026,1,1) or end>date(2026,12,11): raise ValueError('Available Ice Cream data covers 1 January to 11 December 2026')
    if start>end or not 1<=maximum<=100 or any(not math.isfinite(x) for x in (buffer,stop,target)) or buffer<0 or stop<0.5 or target<0.5: raise ValueError('Invalid strategy parameters')
    position=settings.get('option_position','buy')
    if position not in ('buy','sell'): raise ValueError('Choose buying or selling')
    pivot_enabled=settings.get('pivot_filter',False);pnl_enabled=settings.get('pnl_trail',False)
    minute_enabled=settings.get('minute_execution',False)
    if not isinstance(minute_enabled,bool):raise ValueError('Minute execution must be true or false')
    if not isinstance(pivot_enabled,bool) or not isinstance(pnl_enabled,bool):raise ValueError('Pivot and premium TSL switches must be true or false')
    try:
        activation=Decimal(str(settings.get('pnl_activation',1000)))
        profit_step=Decimal(str(settings.get('pnl_profit_step',500)))
        trail_step=Decimal(str(settings.get('pnl_trail_step',500)))
        if not all(x.is_finite() and 0<x<=1000000000 for x in (activation,profit_step,trail_step)):raise ValueError()
    except (ArithmeticError,ValueError,TypeError):raise ValueError('Premium TSL activation and increments must be positive finite numbers')
    paths=[ROOT/'data/index_source/NIFTY50_1min_2025-12.csv']+[ROOT/'data/index_source'/f'NIFTY50_1min_2026-{month:02}.csv' for month in range(1,13)]
    missing_paths=[p.name for p in paths if not p.exists()]
    if missing_paths: raise ValueError('Missing index candle files: '+', '.join(missing_paths))
    bars=load_bars(paths)
    pivots=daily_pivots(bars,ROOT/'calendar_backtest.csv') if pivot_enabled else {}
    atm={}
    for month in range(1,13):
        p=ROOT/'data'/f'NIFTY_ATM_2026-{month:02}.csv'
        if p.exists(): atm.update(load_atm(p))
    client=None; warning=''
    if settings.get('fetch_missing',False):
        try:
            with open(ROOT/'config.yaml') as f:config=yaml.safe_load(f)
            config['provider']['authorized_access_verified']=True;config['provider']['collection_enabled']=True;config['api']['request_interval_seconds']=1
            client=Client(config)
        except (OSError,ValueError) as exc: warning=f'Opstra session unavailable: {exc}'
    tracker=PnlTrail(atm,ROOT/'calendar_backtest.csv',ROOT/'data/time_machine_option_quotes.csv',position,activation,profit_step,trail_step,start,end,client) if pnl_enabled else None
    run_options={}
    if minute_enabled:run_options['minute_execution']=True
    if pivot_enabled:run_options['entry_filter']=lambda direction,bar,price:allows_entry(pivots.get(bar.start.date()),direction,price)
    if tracker:run_options['pnl_exit']=tracker
    trades=[t for t in run(bars,maximum,buffer,stop,target,**run_options) if start<=t['entry_time'].date()<=end]
    if pivot_enabled:
        for trade in trades:trade.update(pivots[trade['entry_candle'].date()])
        unavailable=sorted({b.start.date() for b in bars if start<=b.start.date()<=end and b.start.date() not in pivots})
        if unavailable:warning=(warning+' ' if warning else '')+'Pivot entries blocked for unavailable previous-session data: '+', '.join(map(str,unavailable))+'.'
    if tracker and tracker.warning:
        warning=(warning+' ' if warning else '')+tracker.warning;client=tracker.client
    try:
        rows,requests=enrich(trades,atm,ROOT/'calendar_backtest.csv',client=client,cache_path=ROOT/'data/time_machine_option_quotes.csv',position=position)
    except StopCollection as exc:
        warning=f'Could not retrieve all prices: {exc}'
        rows,requests=enrich(trades,atm,ROOT/'calendar_backtest.csv',cache_path=ROOT/'data/time_machine_option_quotes.csv',position=position)
    if not minute_enabled:apply_same_candle_assumptions(rows)
    if minute_enabled:
        ambiguous_days=set()
        for row in rows:
            if row.get('timing_ambiguous'):ambiguous_days.add(row['entry_time'][:10])
            if row['entry_time'][:10] in ambiguous_days:
                row.update(scenario_option_points=row.get('option_points',''),status='Minute timing unverified: '+row.get('timing_note','earlier ambiguous execution on this day'),option_points='',pnl_approximate=False)
                row['snapshot_status']=row['status']
        warning=(warning+' ' if warning else '')+'Minute execution uses minute-close option snapshots for intraminute fills, not tick fills. Ambiguous sequences and subsequent same-day trades are excluded from verified P&L.'
    uncertain_days=set()
    if tracker:
        requests+=tracker.requests
        for row in rows:
            error=row.pop('_pnl_error',None);day=row['entry_time'][:10]
            if error:uncertain_days.add(day)
            if day in uncertain_days:
                row.update(status='P&L TSL unverified: '+(error or 'earlier missing premium on this day'),option_exit='',option_points='',pnl_approximate=False)
                row['snapshot_status']=row['status']
        if uncertain_days:warning=(warning+' ' if warning else '')+'Some premium TSL paths have missing one-minute prices; affected trades and subsequent signals are unverified.'
    for row in rows:
        try: row['lot_size']=int(Decimal(row.get('entry_lot_size','')))
        except Exception: row['lot_size']=None
    return {'settings':{'start_date':str(start),'end_date':str(end),'max_trades':maximum,'buffer':buffer,'stop':stop,'target':target,'option_position':position,'pivot_filter':pivot_enabled,'pnl_trail':pnl_enabled,'minute_execution':minute_enabled,'pnl_activation':float(activation),'pnl_profit_step':float(profit_step),'pnl_trail_step':float(trail_step)},'trades':rows,'incomplete_option_prices':sum(r.get('snapshot_status',r['status'])!='Complete' for r in rows),'additional_opstra_requests':requests,'warning':warning}

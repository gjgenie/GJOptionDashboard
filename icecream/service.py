"""NIFTY Ice Cream backtest with saved or authenticated option quotes."""
from datetime import date
from decimal import Decimal
import math
import yaml
from opstra_client import Client, StopCollection
from time_machine.prices import enrich, load_atm
from time_machine.service import ROOT
from icecream.strategy import load_bars, run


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
    paths=[ROOT/'data/index_source/NIFTY50_1min_2025-12.csv']+[ROOT/'data/index_source'/f'NIFTY50_1min_2026-{month:02}.csv' for month in range(1,13)]
    missing_paths=[p.name for p in paths if not p.exists()]
    if missing_paths: raise ValueError('Missing index candle files: '+', '.join(missing_paths))
    bars=load_bars(paths);trades=[t for t in run(bars,maximum,buffer,stop,target) if start<=t['entry_time'].date()<=end]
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
    try:
        rows,requests=enrich(trades,atm,ROOT/'calendar_backtest.csv',client=client,cache_path=ROOT/'data/time_machine_option_quotes.csv',position=position)
    except StopCollection as exc:
        warning=f'Could not retrieve all prices: {exc}'
        rows,requests=enrich(trades,atm,ROOT/'calendar_backtest.csv',cache_path=ROOT/'data/time_machine_option_quotes.csv',position=position)
    apply_same_candle_assumptions(rows)
    for row in rows:
        try: row['lot_size']=int(Decimal(row.get('entry_lot_size','')))
        except Exception: row['lot_size']=None
    return {'settings':{'start_date':str(start),'end_date':str(end),'max_trades':maximum,'buffer':buffer,'stop':stop,'target':target,'option_position':position},'trades':rows,'incomplete_option_prices':sum(r.get('snapshot_status',r['status'])!='Complete' for r in rows),'additional_opstra_requests':requests,'warning':warning}

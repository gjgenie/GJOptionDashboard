"""Historical weekly short-strangle preview. Never sends orders or fetches quotes."""
import json
import csv
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo('Asia/Kolkata')
ENTRY_DAYS = (date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 15))
OCT_NOV_EXPIRIES = tuple(date.fromisoformat(day) for day in (
    '2026-10-06','2026-10-13','2026-10-19','2026-10-27',
    '2026-11-03','2026-11-09','2026-11-17','2026-11-23',
    '2026-12-01','2026-12-08','2026-12-15','2026-12-22'))

def review_entries(params):
    period = params.get('review_period', 'december')
    if period == 'oct_nov':
        return OCT_NOV_EXPIRIES[:8]
    if period == 'december':
        return ENTRY_DAYS
    raise ValueError('Choose a valid review period')

def entry_expiry(day, offset, period):
    if period == 'oct_nov':
        return OCT_NOV_EXPIRIES[OCT_NOV_EXPIRIES.index(day) + int(offset)]
    return day + timedelta(days=7*int(offset))
def review_end(now=None):
    """Last completed monitoring minute, capped at 15:15 IST on weekdays."""
    now = (now or datetime.now(TZ)).astimezone(TZ).replace(second=0, microsecond=0)
    if now.weekday() < 5 and now.time() >= time(9, 16):
        return min(now, datetime.combine(now.date(), time(15, 15), TZ))
    previous = now.date() - timedelta(days=1)
    while previous.weekday() >= 5:
        previous -= timedelta(days=1)
    return datetime.combine(previous, time(15, 15), TZ)


def monitoring_minute(at):
    """Ignore 09:15; review regular weekdays from 09:16 through 15:15 IST."""
    return at.weekday() < 5 and time(9, 16) <= at.time() <= time(15, 15)

def closed_days(root=ROOT):
    path = root/'calendar_backtest.csv'
    if not path.exists(): return set()
    with path.open(newline='') as f:
        rows = csv.reader(f)
        next(rows, None)
        return {row[0] for row in rows if len(row)>1 and row[1]=='CLOSED'}


def num(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def get_settings(params):
    if str(params.get('underlying', 'NIFTY')).strip().upper() != 'NIFTY':
        raise ValueError('Only NIFTY snapshots are available; contact the admin for another underlying')
    defaults = {'lots': 1, 'expiry_offset': 2, 'sl_before': -5000, 'target_before': 5000,
                'sl_after': -3000, 'target_after': 3000}
    result = {}
    for key, default in defaults.items():
        n = num(params.get(key, default))
        if n is None or abs(n) > 1000000000:
            raise ValueError(f'Invalid {key}')
        result[key] = n
    if result['lots'] != int(result['lots']) or not 1 <= result['lots'] <= 100:
        raise ValueError('Lots must be a whole number between 1 and 100')
    if result['expiry_offset'] != int(result['expiry_offset']) or not 1 <= result['expiry_offset'] <= 2:
        raise ValueError('Only the next two supported expiries are available')
    if result['sl_before'] >= 0 or result['sl_after'] >= 0 or result['target_before'] <= 0 or result['target_after'] <= 0:
        raise ValueError('Stop losses must be negative and targets must be positive')
    try:
        entry_time = time.fromisoformat(params.get('entry_time', '15:00'))
    except (TypeError, ValueError):
        raise ValueError('Choose a valid entry time')
    if entry_time.second or entry_time.microsecond or entry_time.tzinfo or not time(9, 15) <= entry_time <= time(15, 15):
        raise ValueError('Entry time must be a whole minute between 09:15 and 15:15 IST')
    result['entry_time'] = entry_time
    return result


def chain_path(moment, expiry, root=ROOT):
    return root/'data'/'time_machine_chains'/f'NIFTY_{int(moment.timestamp())}_{expiry}.json'


def entry_from_chain(payload, lots):
    """Use the requested expiry chain for reference and final strikes; ties round down."""
    spot = num(payload.get('spotPrice'))
    lot = num(payload.get('lotsize'))
    if spot is None or spot <= 0 or lot is None or lot <= 0 or lot != int(lot):
        raise ValueError('Spot or contract lot size unavailable')
    chain = payload.get('optionchaindata')
    if not isinstance(chain, list):
        raise ValueError('Option chain unavailable')
    rows = {}
    for row in chain:
        if not isinstance(row, dict): continue
        strike = num(row.get('Strikes'))
        if strike is None or strike <= 0: continue
        if strike in rows: raise ValueError('Duplicate strikes in option chain')
        rows[strike] = row
    upper = [s for s in rows if s > spot]
    lower = [s for s in rows if s < spot]
    if not upper or not lower: raise ValueError('Reference strikes unavailable')
    ce_ref, pe_ref = min(upper), max(lower)
    ce_p, pe_p = num(rows[ce_ref].get('CallLTP')), num(rows[pe_ref].get('PutLTP'))
    if ce_p is None or pe_p is None or min(ce_p, pe_p) < 0:
        raise ValueError('Reference premiums unavailable')
    combined = ce_p + pe_p
    nearest = lambda target: min(rows, key=lambda x: (abs(x-target), x))
    ce, pe = nearest(spot+combined), nearest(spot-combined)
    ce_entry, pe_entry = num(rows[ce].get('CallLTP')), num(rows[pe].get('PutLTP'))
    if ce_entry is None or pe_entry is None or min(ce_entry, pe_entry) < 0:
        raise ValueError('Selling premiums unavailable')
    def f(value): return float(value)
    return {'spot':f(spot),'lot_size':int(lot),'quantity':int(lot*lots),
            'reference_ce':f(ce_ref),'reference_pe':f(pe_ref),'reference_ce_premium':f(ce_p),
            'reference_pe_premium':f(pe_p),'reference_total':f(combined),
            'raw_ce':f(spot+combined),'raw_pe':f(spot-combined),'ce_strike':f(ce),
            'pe_strike':f(pe),'ce_entry':f(ce_entry),'pe_entry':f(pe_entry)}


def trigger(pnl, at, settings):
    """15:00 belongs to the later threshold window; P&L is cumulative."""
    later = at.time() >= time(15, 0)
    if pnl <= settings['sl_after' if later else 'sl_before']: return 'Stop loss'
    if pnl >= settings['target_after' if later else 'target_before']: return 'Target'
    return None


def monitor(entry, moment, expiry, settings, root=ROOT, until=None):
    """Evaluate one fixed pair chronologically; gaps prevent claiming a confirmed exit."""
    until = min(until or review_end(), review_end())
    current = moment
    missing = 0
    observed = 0
    first_candidate = None
    last = None
    closed = closed_days(root)
    while current <= until and current.date() <= expiry:
        if monitoring_minute(current) and current.date().isoformat() not in closed:
            path = chain_path(current, expiry, root)
            try:
                payload = json.loads(path.read_text())
                rows = {num(r.get('Strikes')): r for r in payload['optionchaindata']}
                ce = num(rows[Decimal(str(entry['ce_strike']))].get('CallLTP'))
                pe = num(rows[Decimal(str(entry['pe_strike']))].get('PutLTP'))
                if ce is None or pe is None or ce < 0 or pe < 0:
                    raise ValueError('Missing original contract premiums')
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
                missing += 1
            else:
                observed += 1
                pnl = ((Decimal(str(entry['ce_entry']))-ce)+(Decimal(str(entry['pe_entry']))-pe))*entry['quantity']
                last = {'time':current.isoformat(), 'ce':float(ce), 'pe':float(pe), 'pnl':float(pnl)}
                reason = trigger(pnl, current, settings)
                if reason and first_candidate is None:
                    first_candidate = {**last, 'reason':reason, 'verified':missing == 0}
                    return {'status':'Unverified' if missing else 'Closed', 'exit':first_candidate,
                            'observed':observed, 'missing':missing, 'last':last}
        current += timedelta(minutes=1)
    return {'status':'Unverified' if missing else 'Open', 'exit':first_candidate,
            'observed':observed, 'missing':missing, 'last':last}


def calculate(params, root=ROOT):
    settings = get_settings(params)
    result = []
    for day in review_entries(params):
        # The requested entry dates are verified Tuesday expiries. Offset excludes current expiry.
        expiry = entry_expiry(day, settings['expiry_offset'], params.get('review_period', 'december'))
        moment = datetime.combine(day, settings['entry_time'], TZ)
        trade = {'entry_date':str(day),'entry_time':moment.strftime('%H:%M IST'),'expiry':str(expiry),
                 'status':'Entry data unavailable','detail':f"The exact {moment:%H:%M} chain for the selected expiry is not saved.",
                 'result':None}
        path = chain_path(moment, expiry, root)
        if path.exists():
            try:
                payload = json.loads(path.read_text())
                trade.update(entry_from_chain(payload, settings['lots']))
                trade['monitor'] = monitor(trade, moment, expiry, settings, root)
                trade['status'] = trade['monitor']['status']
                trade['detail'] = ('Exit and P&L cannot be verified while earlier minute snapshots are missing.'
                                   if trade['monitor']['missing'] else
                                   'Prices are historical snapshots; actual fills and source timestamps are not verified.')
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                trade['detail'] = str(exc)
        result.append(trade)
    return {'entries': result, 'review_until': review_end().isoformat(), 'settings': {k:(v.isoformat(timespec='minutes') if isinstance(v,time) else float(v)) for k,v in settings.items()},
            'note':'Historical review only. Missing snapshots prevent a verified exit. No orders are placed.'}

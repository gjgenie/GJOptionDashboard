import csv
import json
import os
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

BASE = ['date','time','requested_timestamp','symbol','expiry','atm_strike','is_atm','snapshot_row_count']


def cell(v):
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(',', ':'))
    if v is None:
        return ''
    return str(v)


def extract(payload, dt, symbol, expiry, strike_mode="ALL"):
    if not isinstance(payload, dict) or not isinstance(payload.get('optionchaindata'), list) or not payload['optionchaindata']:
        raise ValueError('Missing or empty optionchaindata')
    chain = payload['optionchaindata']
    if any(not isinstance(r, dict) or 'Strikes' not in r for r in chain):
        raise ValueError('Each strike must be an object with Strikes')
    strikes = [cell(r['Strikes']) for r in chain]
    if len(set(strikes)) != len(strikes):
        raise ValueError('Duplicate strikes in snapshot')
    def number(x):
        try:
            n = Decimal(str(x))
            return n if n.is_finite() else None
        except (InvalidOperation, ValueError):
            return None
    spot = number(payload.get('spotPrice'))
    numeric = [(number(r['Strikes']), r['Strikes']) for r in chain]
    numeric = [(n, original) for n, original in numeric if n is not None and n > 0]
    atm = min(numeric, key=lambda x: (abs(x[0]-spot), x[0]))[1] if spot is not None and spot > 0 and numeric else None
    if strike_mode == 'ATM':
        if atm is None:
            raise ValueError('Cannot select ATM without a numeric spot price and strike')
        chain = [r for r in chain if number(r['Strikes']) == number(atm)]
        if len(chain) != 1:
            raise ValueError('ATM strike is ambiguous')
    elif strike_mode != 'ALL':
        raise ValueError(f'Unsupported strike mode: {strike_mode}')
    # Always namespace both levels, so evolving schemas cannot collide or overwrite fields.
    metadata = {'meta.' + k: cell(v) for k, v in payload.items() if k != 'optionchaindata'}
    rows = []
    for strike in chain:
        row = dict(date=dt.date().isoformat(), time=dt.strftime('%H:%M:%S'), requested_timestamp=str(int(dt.timestamp())), symbol=symbol, expiry=expiry.isoformat(), atm_strike=cell(atm), is_atm=cell(number(strike['Strikes']) == number(atm)) if atm is not None else '', snapshot_row_count=str(len(chain)))
        row.update(metadata)
        row.update({'strike.' + k: cell(v) for k, v in strike.items()})
        rows.append(row)
    return rows


def read(path):
    if not Path(path).exists(): return []
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def write_atomic(path, rows):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(BASE)
    for row in rows:
        for key in row:
            if key not in fields: fields.append(key)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.snapshot-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def snapshot_key(row):
    return row['symbol'], str(row['requested_timestamp']), row['expiry']


def complete(rows):
    if not rows: return False
    try:
        counts = {int(r['snapshot_row_count']) for r in rows}
        strikes = [r['strike.Strikes'] for r in rows]
        return len(counts) == 1 and counts.pop() == len(rows) and len(set(strikes)) == len(rows)
    except (KeyError, ValueError): return False


def save(path, new):
    existing = read(path); key = snapshot_key(new[0])
    old = [r for r in existing if snapshot_key(r) == key]
    if complete(old): return False
    remaining = [r for r in existing if snapshot_key(r) != key]
    rows = remaining + new
    rows.sort(key=lambda row: (int(row['requested_timestamp']), row['symbol'], row['expiry']))
    write_atomic(path, rows)
    return True

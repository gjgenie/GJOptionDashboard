"""Prepare only the historical chain data needed by the public strangle preview."""
import json
from datetime import date, datetime, time
from pathlib import Path
from .service import ROOT, TZ, num, review_end, closed_days


def snapshot_bundle(root=ROOT):
    chains = {}
    cutoff = review_end()
    for path in (root / 'data' / 'time_machine_chains').glob('NIFTY_*.json'):
        try:
            _, timestamp, expiry = path.stem.split('_')
            at = datetime.fromtimestamp(int(timestamp), TZ)
            if not (date(2026, 10, 1) <= at.date() <= cutoff.date()) or at > cutoff:
                continue
            if at.weekday() >= 5 or not time(9, 15) <= at.time() <= time(15, 15):
                continue
            if expiry not in ('2026-10-13','2026-10-19','2026-10-27','2026-11-03','2026-11-09','2026-11-17','2026-11-23','2026-12-01','2026-12-08','2026-12-15','2026-12-22','2026-12-29'):
                continue
            payload = json.loads(path.read_text())
            rows = payload['optionchaindata']
            if not isinstance(rows, list):
                continue
            def number(value):
                value = num(value)
                return float(value) if value is not None else None
            clean = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                strike = number(row.get('Strikes'))
                if strike is not None and strike > 0:
                    clean.append([strike, number(row.get('CallLTP')), number(row.get('PutLTP'))])
            chains[f'{timestamp}_{expiry}'] = [number(payload.get('spotPrice')), number(payload.get('lotsize')), clean]
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError, OverflowError):
            continue
    return {'chains': chains, 'review_until': cutoff.isoformat(), 'closed_days': sorted(closed_days(root))}

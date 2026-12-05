from collections import defaultdict
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from csv_manager import extract, read, save, complete, snapshot_key
from checkpoint_manager import update
from expiry_resolver import resolve
from timestamp_utils import sessions, minutes


def path_for(config, dt, symbol):
    label = '_ATM' if config.get('options', {}).get('strike_mode', 'ALL') == 'ATM' else ''
    return Path(config['storage']['output_directory']) / dt.strftime('%Y-%m') / f'{symbol}{label}_{dt.date()}.csv'


def store(payload, dt, symbol, expiry, config):
    rows = extract(payload, dt, symbol, expiry, config.get('options', {}).get('strike_mode', 'ALL'))
    saved = save(path_for(config, dt, symbol), rows)
    update(config['recovery']['checkpoint_file'], '|'.join(snapshot_key(rows[0])), {'rows': len(rows), 'status': 'complete'})
    return len(rows) if saved else 0


def planned(config, start, end, only_time=None):
    now = datetime.now(ZoneInfo(config['market']['timezone']))
    for day, session in sessions(start, end, config):
        expiry = resolve(day, config)
        for dt in minutes(day, session, config):
            if only_time and dt.strftime('%H:%M') != only_time: continue
            if dt > now: raise ValueError(f'Future timestamp: {dt}')
            yield dt, expiry


def collect(config, client, plan):
    symbol = config['market']['symbol']; by_path = {}; count = saved = skipped = 0
    cap = int(config['api']['max_requests_per_run'])
    for dt, expiry in plan:
        path = path_for(config, dt, symbol)
        if path not in by_path:
            groups = defaultdict(list)
            for r in read(path): groups[snapshot_key(r)].append(r)
            by_path[path] = {k for k, rows in groups.items() if complete(rows)}
        key = (symbol, str(int(dt.timestamp())), expiry.isoformat())
        if key in by_path[path]: skipped += 1; continue
        if count >= cap:
            print(f'Run cap {cap} reached; use resume to continue.'); break
        count += 1
        payload = client.fetch(dt, symbol, expiry)
        if payload is None:
            update(config['recovery']['checkpoint_file'], '|'.join(key), {'status':'missing'})
            continue
        try:
            rows = store(payload, dt, symbol, expiry, config)
        except ValueError as e:
            update(config['recovery']['checkpoint_file'], '|'.join(key), {'status':'invalid', 'error':str(e)})
            continue
        by_path[path].add(key); saved += 1
        print(f'{dt.isoformat()} expiry={expiry} rows={rows} requested={count} saved={saved} skipped={skipped}', flush=True)
    print(f'Unique requests: {count}; saved snapshots: {saved}; already complete: {skipped}')

"""Collect the approved November 2026 NIFTY ATM sample, sequentially and resumably."""
import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path
from collections import Counter
import yaml
from csv_manager import read, snapshot_key, complete
from historical_collector import collect, path_for
from timestamp_utils import sessions, minutes, parse_date
from opstra_client import Client
from main import merge

START, END = date(2026,11,1), date(2026,11,30)


def plan(config):
    for day, row in sessions(START, END, config):
        expiry = parse_date(row['expiry'])
        if expiry < day: raise ValueError(f'Invalid expiry on {day}')
        for dt in minutes(day, row, config):
            yield dt, expiry


def report(config):
    expected = list(plan(config))
    by_day = {}
    for dt, expiry in expected:
        if dt.date() not in by_day:
            groups = {}
            for row in read(path_for(config, dt, config['market']['symbol'])):
                groups.setdefault(snapshot_key(row), []).append(row)
            by_day[dt.date()] = groups
    counts = Counter(); missing = []
    for dt, expiry in expected:
        day = str(dt.date()); counts[(day, 'expected')] += 1
        key = (config['market']['symbol'],str(int(dt.timestamp())),str(expiry))
        rows = by_day[dt.date()].get(key, [])
        if not complete(rows) or len(rows) != 1 or rows[0].get('is_atm') != 'True':
            missing.append([dt.isoformat(), str(expiry), 'missing or incomplete']); counts[(day, 'missing')] += 1
        else:
            counts[(day, 'saved')] += 1
            for k in ('strike.CallLTP', 'strike.PutLTP'):
                if rows[0].get(k, '') in ('', '-'): counts[(day, 'missing_premiums')] += 1
    Path('reports').mkdir(exist_ok=True)
    with open('reports/november_2026_missing.csv','w',newline='') as f:
        w=csv.writer(f);w.writerow(['requested_time_ist','expiry','issue']);w.writerows(missing)
    days = [{'date':str(d),'planned':counts[(str(d),'expected')],'saved':counts[(str(d),'saved')], 'missing':counts[(str(d),'missing')], 'missing_premium_values':counts[(str(d),'missing_premiums')]} for d in sorted(by_day)]
    summary={'period':'2026-11-01 to 2026-11-30','strike_mode':'ATM', 'planned_snapshots':len(expected), 'saved_snapshots':sum(x['saved'] for x in days), 'missing_snapshots':len(missing),'days':days, 'source_timestamp_available':False}
    Path('reports/november_2026_summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps({k:v for k,v in summary.items() if k!='days'}),flush=True)
    if summary['saved_snapshots']:
        merge(config,'2026-11',False)
    return summary


def main():
    with open('config.yaml') as f: config=yaml.safe_load(f)
    config['provider']['authorized_access_verified']=True
    config['provider']['collection_enabled']=True
    config['market']['calendar_file']='calendar_november_2026.csv'
    config['api']['request_interval_seconds']=0.5
    config['api']['max_requests_per_run']=7205
    status=0
    try:
        collect(config,Client(config),plan(config))
    except (Exception, KeyboardInterrupt) as e:
        status=1
        print(f'Collection stopped: {type(e).__name__}: {e}',file=sys.stderr,flush=True)
    finally:
        report(config)
    return status

if __name__=='__main__': sys.exit(main())

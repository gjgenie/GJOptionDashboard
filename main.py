import argparse, csv, gzip, hashlib, io, json, statistics, sys, time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import yaml
from dotenv import load_dotenv
from timestamp_utils import parse_date
from expiry_resolver import parse_expiry, resolve
from historical_collector import store, planned, collect
from csv_manager import read, BASE
from data_validator import validate
from opstra_client import Client, StopCollection


def config_load(path):
    with open(path) as f: config = yaml.safe_load(f)
    return config


def merge(config, month, compress):
    mode = config.get('options', {}).get('strike_mode', 'ALL')
    label = '_ATM' if mode == 'ATM' else ''
    paths = sorted((Path(config['storage']['output_directory']) / month).glob(f"{config['market']['symbol']}{label}_????-??-??.csv"))
    if not paths: raise ValueError('No daily CSV files found')
    fields = list(BASE)
    for path in paths:
        with path.open(newline='', encoding='utf-8') as f:
            for field in csv.DictReader(f).fieldnames or []:
                if field not in fields: fields.append(field)
    out = Path(config['storage']['output_directory']) / f"{config['market']['symbol']}_{'ATM' if mode == 'ATM' else 'FULL_CHAIN'}_{month}.csv{' .gz'.strip() if compress else ''}"
    opener = gzip.open if compress else open
    with opener(out, 'wt', newline='', encoding='utf-8') as target:
        writer=csv.DictWriter(target,fieldnames=fields); writer.writeheader()
        for path in paths:
            with path.open(newline='', encoding='utf-8') as src: writer.writerows(csv.DictReader(src))
    print(out)


def main():
    parser = argparse.ArgumentParser(description='Historical option-chain collection')
    parser.add_argument('--config', default='config.yaml')
    sub = parser.add_subparsers(dest='command',required=True)
    for name in ('doctor','plan','verify','resume','retry-missing','validate','report'): sub.add_parser(name)
    p=sub.add_parser('benchmark'); p.add_argument('--requests', type=int, default=None)
    p=sub.add_parser('collect'); p.add_argument('--date'); p.add_argument('--time'); p.add_argument('--start'); p.add_argument('--end')
    p=sub.add_parser('import-json'); p.add_argument('--file',required=True); p.add_argument('--date',required=True); p.add_argument('--time',required=True); p.add_argument('--expiry',required=True)
    p=sub.add_parser('merge'); p.add_argument('--month',required=True); p.add_argument('--compress',action='store_true')
    a=parser.parse_args(); load_dotenv(); c=config_load(a.config)
    if a.command == 'doctor':
        print(f"Authorization verified: {c['provider']['authorized_access_verified']}; network enabled: {c['provider']['collection_enabled']}; one-minute verified: {c['api']['one_minute_verified']}")
        for f in (c['market']['calendar_file'],c['expiry']['contracts_file']): print(f'{f}: {"present" if Path(f).exists() else "MISSING (verified input required)"}')
        return
    if a.command == 'import-json':
        dt=datetime.fromisoformat(f'{a.date}T{a.time}').replace(tzinfo=ZoneInfo(c['market']['timezone']))
        if dt > datetime.now(dt.tzinfo): raise ValueError('Future timestamps are not accepted')
        with open(a.file, encoding='utf-8') as f: payload=json.load(f)
        print('Rows saved:',store(payload,dt,c['market']['symbol'],parse_expiry(a.expiry),c)); return
    if a.command == 'merge': merge(c,a.month,a.compress); return
    start=parse_date(getattr(a,'date',None) or getattr(a,'start',None) or c['historical']['start_date'])
    end=parse_date(getattr(a,'date',None) or getattr(a,'end',None) or c['historical']['end_date'])
    if end < start: raise ValueError('End precedes start')
    if a.command in ('validate','report'):
        try: plan=list(planned(c,start,end))
        except (FileNotFoundError, ValueError) as e:
            print(f'Coverage not checked: {e}'); plan=None
        print(json.dumps(validate(c,plan),indent=2)); return
    if a.command == 'plan':
        plan=list(planned(c,start,end)); print(f'Trading days: {len(set(dt.date() for dt,_ in plan))}; planned snapshots: {len(plan)}'); return
    client=Client(c)
    if a.command in ('verify','benchmark'):
        # Explicit 20-Nov test day and historical contract must be supplied in verified inputs.
        day=parse_date('2026-11-20'); exp=resolve(day,c)
        start_dt=datetime(2026,11,20,10,0,tzinfo=ZoneInfo(c['market']['timezone']))
        n=11 if a.command=='verify' else (a.requests or c['api']['benchmark_requests'])
        if n < 1 or n > c['api']['max_requests_per_run']: raise ValueError('Request count outside configured run cap')
        records=[]; begin=time.monotonic()
        for i in range(n):
            dt=start_dt+timedelta(minutes=i); t=time.monotonic(); payload=client.fetch(dt,c['market']['symbol'],exp)
            records.append({'requested':dt.isoformat(),'seconds':round(time.monotonic()-t,3),'hash':hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest() if payload else '', 'spot':payload.get('spotPrice') if payload else '', 'futures':payload.get('futuresPrice') if payload else '', 'strikes':len(payload['optionchaindata']) if payload else 0})
        Path('reports').mkdir(exist_ok=True)
        with open(f'reports/{a.command}.csv','w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=records[0].keys()); w.writeheader(); w.writerows(records)
        elapsed=time.monotonic()-begin
        print(f'{len(records)} observations in {elapsed:.1f}s; results in reports/{a.command}.csv')
        print('Observations alone cannot prove one-minute source resolution; obtain provider confirmation and review evidence.')
        return
    if not c['api']['one_minute_verified']:
        raise StopCollection('Collection blocked until genuine one-minute source resolution is independently verified')
    plan=planned(c,start,end,getattr(a,'time',None))
    collect(c,client,plan)

if __name__ == '__main__':
    try: main()
    except (ValueError, OSError, StopCollection, KeyError) as e:
        print(f'Error: {e}',file=sys.stderr); sys.exit(1)
    except KeyboardInterrupt:
        print('\nInterrupted; completed snapshots are retained.', file=sys.stderr); sys.exit(130)

"""Resume one-minute NIFTY ATM snapshots into daily and monthly CSVs."""
import argparse
import csv
import fcntl
import json
import os
import sys
import tempfile
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo
import yaml
from csv_manager import extract, read, complete, snapshot_key, write_atomic
from historical_collector import path_for
from opstra_client import Client, StopCollection
from timestamp_utils import sessions, minutes, parse_date

ROOT=Path(__file__).resolve().parent
LOCAL=threading.local()


def plan(config,start,end):
    now=datetime.now(ZoneInfo(config['market']['timezone']))
    for day,session in sessions(start,end,config):
        expiry=parse_date(session['expiry'])
        if expiry<day: raise ValueError(f'Expiry is before trading day {day}')
        for dt in minutes(day,session,config):
            if dt>now: raise ValueError(f'Future timestamp: {dt}')
            yield dt,expiry


def existing_rows(path):
    rows=read(path); groups={}
    for row in rows: groups.setdefault(snapshot_key(row),[]).append(row)
    valid={k for k,v in groups.items() if complete(v) and len(v)==1 and v[0].get('is_atm')=='True'}
    return rows,valid


def premium_issues(rows):
    count=0
    for row in rows:
        for field in ('strike.CallLTP','strike.PutLTP'):
            try:
                value=Decimal(str(row.get(field,'')))
                if not value.is_finite() or value<0:count+=1
            except (InvalidOperation,ValueError):count+=1
    return count


def key(dt,expiry):
    return ('NIFTY',str(int(dt.timestamp())),expiry.isoformat())


def fetch_snapshot(config,item,cancel_event):
    if not hasattr(LOCAL,'client'): LOCAL.client=Client(config,cancel_event=cancel_event)
    dt,expiry=item
    payload=LOCAL.client.fetch(dt,'NIFTY',expiry)
    if payload is None:return None
    try:
        return extract(payload,dt,'NIFTY',expiry,'ATM')[0]
    except (ValueError,TypeError,KeyError):return None


def collect(config,items,limit=None,workers=4):
    paths={}; todo=[]; skipped=0
    for item in items:
        dt,expiry=item;p=path_for(config,dt,'NIFTY')
        if p not in paths:
            rows,valid=existing_rows(p);paths[p]={'rows':rows,'valid':valid,'pending':[]}
        if key(dt,expiry) in paths[p]['valid']:skipped+=1
        else:todo.append(item)
    if limit is not None:todo=todo[:limit]
    print(f'Planned {len(items)} snapshots; already saved {skipped}; requests this run {len(todo)}.',flush=True)
    counts=Counter(); failures=[]
    def flush():
        for p,state in paths.items():
            if not state['pending']:continue
            updates={snapshot_key(row):row for row in state['pending']}
            rows=[r for r in state['rows'] if snapshot_key(r) not in updates]+list(updates.values())
            rows.sort(key=lambda r:(int(r['requested_timestamp']),r.get('expiry','')))
            write_atomic(p,rows);state['rows']=rows;state['valid'].update(updates);state['pending'].clear()
    stop=None; pending={}; iterator=iter(todo);cancel_event=threading.Event()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        def submit_next():
            try:item=next(iterator)
            except StopIteration:return False
            pending[pool.submit(fetch_snapshot,config,item,cancel_event)]=item;return True
        for _ in range(workers):submit_next()
        try:
            while pending:
                done,_=wait(pending,return_when=FIRST_COMPLETED)
                for future in done:
                    item=pending.pop(future);dt,expiry=item;counts['attempted']+=1
                    try:row=future.result()
                    except Exception as exc:
                        stop=exc;failures.append((dt.isoformat(),expiry.isoformat(),type(exc).__name__))
                        cancel_event.set()
                    else:
                        if row is None:
                            counts['missing']+=1;failures.append((dt.isoformat(),expiry.isoformat(),'no valid ATM snapshot'))
                        else:
                            paths[path_for(config,dt,'NIFTY')]['pending'].append(row);counts['saved']+=1
                    if stop is None:submit_next()
                if counts['attempted']%100<workers:
                    flush()
                    print(f"Attempted {counts['attempted']}/{len(todo)}; saved {counts['saved']}; missing {counts['missing']}",flush=True)
                if sum(len(s['pending']) for s in paths.values())>=20:flush()
        except BaseException:
            cancel_event.set()
            for future in pending:future.cancel()
            raise
        finally:flush()
    Path('reports').mkdir(exist_ok=True)
    with open('reports/history_last_run_failures.csv','w',newline='') as f:
        writer=csv.writer(f);writer.writerow(['requested_time_ist','expiry','reason']);writer.writerows(failures)
    print(f"Run finished: attempted {counts['attempted']}, saved {counts['saved']}, missing {counts['missing']}, previously saved {skipped}.",flush=True)
    if stop:raise StopCollection(f'Collection stopped: {stop}')
    return counts


def report(config,items):
    by_path={};missing=[];days=Counter()
    for dt,expiry in items:
        p=path_for(config,dt,'NIFTY')
        if p not in by_path:by_path[p]=existing_rows(p)[1]
        d=dt.date().isoformat();days[(d,'planned')]+=1
        if key(dt,expiry) in by_path[p]:days[(d,'saved')]+=1
        else:missing.append((dt.isoformat(),expiry.isoformat(),'missing or invalid'))
    Path('reports').mkdir(exist_ok=True)
    start,end=items[0][0].date(),items[-1][0].date()
    name=f'{start}_{end}'
    with open(f'reports/history_missing_{name}.csv','w',newline='') as f:
        w=csv.writer(f);w.writerow(['requested_time_ist','expiry','issue']);w.writerows(missing)
    saved_rows=[]
    for p in by_path:
        saved_rows.extend(row for row in read(p) if row.get('date','') >= str(start) and row.get('date','') <= str(end))
    summary={'start':str(start),'end':str(end),'planned':len(items),'saved':len(items)-len(missing),'missing':len(missing),'missing_or_invalid_premium_fields':premium_issues(saved_rows),'days':[{'date':d,'planned':days[(d,'planned')],'saved':days[(d,'saved')]} for d in sorted({x[0] for x in days})]}
    Path(f'reports/history_summary_{name}.json').write_text(json.dumps(summary,indent=2)+'\n')
    print('Coverage:',json.dumps({k:v for k,v in summary.items() if k!='days'}),flush=True)
    return summary


def merge_month(config,month):
    folder=Path(config['storage']['output_directory']);paths=sorted((folder/month).glob('NIFTY_ATM_????-??-??.csv'))
    if not paths:return
    rows=[]
    for p in paths:rows.extend(read(p))
    if not rows:return
    out=folder/f'NIFTY_ATM_{month}.csv'
    write_atomic(out,rows)
    print(f'Monthly CSV: {out} ({len(rows)} rows)',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start',required=True,type=date.fromisoformat)
    parser.add_argument('--end',required=True,type=date.fromisoformat)
    parser.add_argument('--calendar',default='calendar_sep_nov_2026.csv')
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--interval',type=float,default=1.5,help='Minimum seconds between requests per worker')
    parser.add_argument('--limit',type=int,help='Maximum new snapshots to request, useful for a sample')
    parser.add_argument('--report-only',action='store_true')
    args=parser.parse_args()
    if args.end<args.start or not 1<=args.workers<=8 or not 0.2<=args.interval<=60 or (args.limit is not None and args.limit<1):parser.error('Invalid date range, workers (1–8), interval (0.2–60) or limit')
    os.chdir(ROOT)
    with open('config.yaml') as f:config=yaml.safe_load(f)
    config['market']['calendar_file']=args.calendar
    config['provider']['authorized_access_verified']=True
    config['provider']['collection_enabled']=True
    config['api']['request_interval_seconds']=args.interval
    items=list(plan(config,args.start,args.end))
    if not items:raise ValueError('No open market sessions in date range')
    Path('checkpoints').mkdir(exist_ok=True)
    with open('checkpoints/history_collector.lock','a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Another historical collector is running; try again after it stops')
        status=0
        try:
            if not args.report_only:collect(config,items,args.limit,args.workers)
        except (StopCollection,OSError,KeyboardInterrupt) as exc:
            print(f'Stopped: {exc}',file=sys.stderr,flush=True);status=1
        finally:
            report(config,items)
            for month in sorted({dt.strftime('%Y-%m') for dt,_ in items}):merge_month(config,month)
        return status


if __name__=='__main__':
    try:sys.exit(main())
    except (ValueError,OSError) as exc:raise SystemExit(str(exc))

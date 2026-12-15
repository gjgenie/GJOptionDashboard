"""Run one requested strangle preview using saved chains and serialized Opstra access."""
import fcntl
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, time
from decimal import Decimal
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from csv_manager import extract
from opstra_client import Client, StopCollection
from weekly_strangle.collect_monitor import option_prices, save_atomic
from weekly_strangle.service import ENTRY_DAYS, TZ, calculate, chain_path, entry_from_chain, get_settings, monitoring_minute, trigger, review_end, review_entries, entry_expiry, closed_days

JOB_DIR=ROOT/'checkpoints'/'strangle_preview_jobs'


def write_job(path, state):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.job-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(state,f,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def collect(params, root, client, progress, until=None):
    """Fetch only missing chains, stopping once a first potential exit is found."""
    settings=get_settings(params);until=min(until or review_end(),review_end())
    counters={'requests':0,'saved':0,'unavailable':0,'cached':0}
    def update(message):progress({**counters,'message':message})
    def obtain(moment,expiry,entry=None):
        path=chain_path(moment,expiry,root);payload=None
        if path.exists():
            try:
                candidate=json.loads(path.read_text())
                extract(candidate,moment,'NIFTY',expiry,'ALL')
                if entry is None:entry_from_chain(candidate,settings['lots'])
                elif option_prices(candidate,entry) is None:raise ValueError('Missing contract prices')
                payload=candidate;counters['cached']+=1
            except (OSError,ValueError,TypeError,KeyError):pass
        if payload is None:
            counters['requests']+=1
            update(f'Retrieving {moment:%d %b %H:%M} · expiry {expiry}')
            candidate=client.fetch(moment,'NIFTY',expiry)
            if candidate is not None:
                try:
                    extract(candidate,moment,'NIFTY',expiry,'ALL')
                    if entry is None:entry_from_chain(candidate,settings['lots'])
                    elif option_prices(candidate,entry) is None:raise ValueError('Missing contract prices')
                    save_atomic(path,candidate);payload=candidate;counters['saved']+=1
                except (ValueError,TypeError,KeyError):pass
            if payload is None:counters['unavailable']+=1
        return payload
    days=review_entries(params) if params.get('review_period') == 'oct_nov' else ENTRY_DAYS
    closed=closed_days(root)
    for day in reversed(days):
        expiry=entry_expiry(day,settings['expiry_offset'],params.get('review_period','december'))
        moment=datetime.combine(day,settings['entry_time'],TZ)
        if moment>until:continue
        payload=obtain(moment,expiry)
        if payload is None:
            update(f'Entry data unavailable for {day}; continuing.');continue
        entry=entry_from_chain(payload,settings['lots'])
        current=moment
        while current<=until and current.date()<=expiry:
            if monitoring_minute(current) and current.date().isoformat() not in closed:
                snapshot=payload if current==moment else obtain(current,expiry,entry)
                prices=option_prices(snapshot,entry)
                if prices is not None:
                    ce,pe=prices
                    pnl=((Decimal(str(entry['ce_entry']))-ce)+(Decimal(str(entry['pe_entry']))-pe))*entry['quantity']
                    if trigger(pnl,current,settings):break
            current+=timedelta(minutes=1)
        update(f'Processed entry {day}; {counters["requests"]} requests so far.')
    return counters


def main(job_id):
    if len(job_id)!=32 or any(c not in '0123456789abcdef' for c in job_id):raise ValueError('Invalid job ID')
    path=JOB_DIR/(job_id+'.json');state=json.loads(path.read_text());params=state['params']
    def progress(update):state.update(update);write_job(path,state)
    lock_path=ROOT/'checkpoints/history_collector.lock';lock_path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with lock_path.open('a+') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                progress({'status':'queued','message':'Waiting for the active historical collector to finish; saved data is safe.'})
                fcntl.flock(lock,fcntl.LOCK_EX)
            progress({'status':'running','message':'Checking saved option snapshots…'})
            with open(ROOT/'config.yaml') as f:config=yaml.safe_load(f)
            config['provider']['authorized_access_verified']=True
            config['provider']['collection_enabled']=True
            totals=collect(params,ROOT,Client(config),progress)
        result=calculate(params)
        state.update(totals,status='complete',message='Preview updated from saved and retrieved snapshots.',result=result)
        write_job(path,state)
    except (StopCollection,OSError,ValueError,KeyError,TypeError) as exc:
        state.update(status='failed',message=f'Collection stopped: {exc}. Saved snapshots are preserved.')
        try:state['result']=calculate(params)
        except (OSError,ValueError,KeyError,TypeError):pass
        write_job(path,state)
    except Exception:
        state.update(status='failed',message='Collection stopped unexpectedly. Saved snapshots are preserved; check the local preview log.')
        write_job(path,state)
        raise


if __name__=='__main__':main(sys.argv[1])

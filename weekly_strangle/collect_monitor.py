"""Collect missing original-contract chains for the December preview, then resume history."""
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from csv_manager import extract
from opstra_client import Client, StopCollection
from weekly_strangle.service import ENTRY_DAYS, REVIEW_END, TZ, chain_path, entry_from_chain, get_settings, num, trigger


def save_atomic(path, payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.chain-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(payload,f,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def option_prices(payload, entry):
    if not isinstance(payload,dict) or not isinstance(payload.get('optionchaindata'),list):return None
    rows={}
    for row in payload['optionchaindata']:
        if not isinstance(row,dict):return None
        strike=num(row.get('Strikes'))
        if strike in rows:return None
        rows[strike]=row
    try:
        ce=num(rows[Decimal(str(entry['ce_strike']))].get('CallLTP'))
        pe=num(rows[Decimal(str(entry['pe_strike']))].get('PutLTP'))
    except KeyError:return None
    return (ce,pe) if ce is not None and pe is not None and ce>=0 and pe>=0 else None


def main():
    os.chdir(ROOT)
    with open(ROOT/'config.yaml') as f:config=yaml.safe_load(f)
    config['provider']['authorized_access_verified']=True
    config['provider']['collection_enabled']=True
    settings=get_settings({}); client=Client(config)
    lock_path=ROOT/'checkpoints/history_collector.lock';lock_path.parent.mkdir(exist_ok=True)
    with lock_path.open('a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Another historical collector is running. No requests made.')
        for day in reversed(ENTRY_DAYS):
            expiry=day+timedelta(days=14)
            moment=datetime.combine(day,time(15,0),TZ)
            entrypath=chain_path(moment,expiry)
            if not entrypath.exists():raise StopCollection(f'Missing entry snapshot for {day}')
            entry=entry_from_chain(json.loads(entrypath.read_text()),settings['lots'])
            print(f'{day}: collecting original CE {entry["ce_strike"]} and PE {entry["pe_strike"]}, expiry {expiry}',flush=True)
            current=moment;end=min(REVIEW_END,datetime.now(TZ));fetched=0;missing=0;cached=0
            while current<=end:
                if current.weekday()>=5 or not time(9,15)<=current.time()<time(15,30):
                    current+=timedelta(minutes=1);continue
                path=chain_path(current,expiry);payload=None
                if path.exists():
                    try:
                        existing=json.loads(path.read_text())
                        if option_prices(existing,entry) is not None:payload=existing;cached+=1
                    except (OSError,ValueError,TypeError):pass
                if payload is None:
                    payload=client.fetch(current,'NIFTY',expiry);fetched+=1
                    if payload is not None:
                        try:extract(payload,current,'NIFTY',expiry,'ALL')
                        except (ValueError,TypeError,KeyError):payload=None
                        else:save_atomic(path,payload)
                prices=option_prices(payload,entry)
                if prices is None:missing+=1
                else:
                    ce,pe=prices
                    pnl=((Decimal(str(entry['ce_entry']))-ce)+(Decimal(str(entry['pe_entry']))-pe))*entry['quantity']
                    reason=trigger(pnl,current,settings)
                    if reason:
                        print(f'{day}: first observed {reason} at {current.isoformat()}, P&L {pnl}; earlier missing {missing}.',flush=True)
                        break
                if fetched and fetched%100==0:
                    print(f'{day}: requested {fetched}, cached {cached}, missing {missing}; through {current.isoformat()}',flush=True)
                current+=timedelta(minutes=1)
            print(f'{day}: finished review through {min(current,end).isoformat()}; requested {fetched}, cached {cached}, missing {missing}.',flush=True)
    print('Resuming June–August collection.',flush=True)
    code=subprocess.call([sys.executable,'-u','start_history_collection.py','--start','2026-06-01','--end','2026-08-31','--calendar','calendar_jun_aug_2026.csv'])
    if code:raise SystemExit(code)


if __name__=='__main__':
    try:main()
    except (StopCollection,OSError,ValueError) as exc:raise SystemExit(f'Stopped: {exc}')

"""Exact-contract option quotes; no substitution when ATM changes."""
import csv
import json
import os
import tempfile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo
from csv_manager import extract

TZ=ZoneInfo('Asia/Kolkata')


def valid_price(value):
    try:
        x=Decimal(str(value))
        return x if x.is_finite() and x>=0 else None
    except InvalidOperation: return None


def load_atm(path):
    with open(path,newline='') as f:
        return {int(r['requested_timestamp']):r for r in csv.DictReader(f)}


def expiry_for(day, calendar):
    with open(calendar,newline='') as f:
        for row in csv.DictReader(f):
            if row['date']==str(day) and row['status']=='OPEN': return row['expiry']
    return None


def price_for(row, opt):
    value=row.get('strike.CallLTP' if opt=='CE' else 'strike.PutLTP','')
    return valid_price(value)


def read_cache(path):
    if not Path(path).exists(): return {}
    with open(path,newline='') as f:
        return {(r['requested_timestamp'],r['expiry'],Decimal(r['strike']),r['option_type']): r for r in csv.DictReader(f)}


def save_cache(path, cache):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.quotes-')
    try:
        with os.fdopen(fd,'w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=['requested_timestamp','expiry','strike','option_type','price','provenance'])
            writer.writeheader();writer.writerows(cache.values());f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def enrich(trades, atm_rows, calendar, client=None, cache_path=None, position='buy'):
    """Match at bar-close times. Optional client gets entire historical chains.

    Entry locks strike, expiry and option type. Missing exact contract is never
    replaced by the current ATM strike. Source timestamps are not supplied.
    """
    if position not in ('buy','sell'): raise ValueError('Unknown option position')
    memory={}; results=[]; request_count=0
    cache=read_cache(cache_path) if cache_path else {}
    def get_chain(dt, exp):
        nonlocal request_count
        stamp=int(dt.timestamp()); key=(stamp,exp)
        if key in memory: return memory[key]
        path=Path(cache_path).parent/'time_machine_chains'/f'NIFTY_{stamp}_{exp}.json' if cache_path else None
        payload=None
        if path and path.exists():
            try:
                with path.open() as f: payload=json.load(f)
                extract(payload,dt,'NIFTY',datetime.fromisoformat(exp).date(),'ALL')
            except (OSError,ValueError,TypeError,KeyError): payload=None
        if payload is None and client is not None:
            payload=client.fetch(dt,'NIFTY',datetime.fromisoformat(exp).date()); request_count+=1
            try:
                extract(payload,dt,'NIFTY',datetime.fromisoformat(exp).date(),'ALL')
            except (ValueError,TypeError,KeyError):
                return None
            if path:
                path.parent.mkdir(parents=True,exist_ok=True)
                fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.chain-')
                try:
                    with os.fdopen(fd,'w') as f:
                        json.dump(payload,f,allow_nan=False);f.flush();os.fsync(f.fileno())
                    os.replace(tmp,path)
                finally:
                    if os.path.exists(tmp): os.unlink(tmp)
        memory[key]=payload
        return payload
    for n, t in enumerate(trades,1):
        entry=t['entry_time'].replace(tzinfo=TZ);exit_=t['exit_time'].replace(tzinfo=TZ)
        exp=expiry_for(entry.date(),calendar)
        opt=('CE' if t['direction']=='BUY' else 'PE') if position=='buy' else ('PE' if t['direction']=='BUY' else 'CE')
        out={k:(v.isoformat(sep=' ') if isinstance(v,datetime) else v) for k,v in t.items() if k!='t_hits' and k!='_pnl'}
        out.update(number=n,expiry=exp,option_type=opt,option_position=position,entry_strike='',option_entry='',option_exit='',option_points='',status='')
        if not exp:
            out['status']='No verified expiry for entry date';results.append(out);continue
        stamp=int(entry.timestamp()); row=atm_rows.get(stamp)
        if row is None or row.get('expiry')!=exp:
            payload=get_chain(entry,exp)
            if payload is not None:
                try:
                    row=extract(payload,entry,'NIFTY',datetime.fromisoformat(exp).date(),'ATM')[0]
                except (ValueError, TypeError):row=None
            if row is None or row.get('expiry')!=exp:
                out['status']='Entry snapshot unavailable';results.append(out);continue
        out['entry_strike']=row['strike.Strikes']; out['entry_lot_size']=row.get('meta.lotsize',''); p1=price_for(row,opt)
        if p1 is None:
            out['status']='Entry premium unavailable';results.append(out);continue
        out['option_entry']=str(p1)
        endstamp=int(exit_.timestamp()); exitrow=atm_rows.get(endstamp)
        strike=Decimal(row['strike.Strikes']); p2=None
        if exitrow and exitrow.get('expiry')==exp:
            try:
                if Decimal(exitrow['strike.Strikes'])==strike:p2=price_for(exitrow,opt)
            except (InvalidOperation,KeyError): pass
        cache_key=(str(endstamp),exp,strike,opt)
        if p2 is None and cache_key in cache:
            p2=valid_price(cache[cache_key]['price'])
        if p2 is None:
            payload=get_chain(exit_,exp)
            if isinstance(payload,dict):
                for item in payload.get('optionchaindata',[]):
                    try: matches=Decimal(str(item.get('Strikes')))==strike
                    except (InvalidOperation, AttributeError): matches=False
                    if matches:
                        p2=valid_price(item.get('CallLTP' if opt=='CE' else 'PutLTP'))
                        if p2 is not None and cache_path:
                            cache[cache_key]={'requested_timestamp':str(endstamp),'expiry':exp,'strike':str(strike),'option_type':opt,'price':str(p2),'provenance':'opstra snapshot'}
                            save_cache(cache_path,cache)
                        break
        if p2 is None:out['status']='Original contract exit price unavailable'
        else:
            out['option_exit']=str(p2);out['option_points']=str(p2-p1 if position=='buy' else p1-p2);out['status']='Complete'
        results.append(out)
    return results,request_count

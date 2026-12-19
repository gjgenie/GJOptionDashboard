"""Local-only report server. No remote access or account credentials in the page."""
import argparse
import json
import fcntl
import hashlib
import os
import re
import subprocess
import sys
import threading
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from time_machine.service import calculate, ROOT
from icecream.service import calculate as calculate_icecream
from weekly_strangle.service import calculate as calculate_strangle
from weekly_strangle.service import get_settings as validate_strangle
from weekly_strangle.preview_job import JOB_DIR, write_job
from uuid import uuid4

LOCK=threading.Lock()

def save_local_backtest(result):
    """Keep a result for the next explicit public report export."""
    settings=result['settings']
    key=hashlib.sha256(json.dumps(settings,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    directory=ROOT/'data'/'time_machine_saved_runs'
    directory.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=directory,prefix='.run-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w') as out:
            json.dump(result,out,allow_nan=False,separators=(',',':'))
        os.replace(tmp,directory/(key+'.json'))
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def prepared_backtest(payload):
    path=ROOT/'site-data/prepared-comparisons.json'
    if not path.exists() or not isinstance(payload,dict):return None
    try:
        data=json.loads(path.read_text())
        start=payload.get('start_date');end=payload.get('end_date')
        if not start or not end or start>end or start<data['start_date'] or end>data['end_date']:return None
        defaults={'source':'python','option_position':'buy','trail':True,'operator':False,'risk_reward':6,
                  'buffer_pct':0.01,'pivot_filter':False,'pnl_trail':False,'risk_management':False,'pnl_activation':1000,'pnl_profit_step':500,'pnl_trail_step':500}
        for variant in data['variants']:
            settings=variant['settings']
            if not all(payload.get(key,default)==settings.get(key,default if key in ('risk_management','pivot_filter') else None) for key,default in defaults.items()):continue
            result=dict(variant);result['settings']={**settings,'start_date':start,'end_date':end}
            result['trades']=[row for row in variant['trades'] if start<=row['entry_time'][:10]<=end]
            result['complete_option_prices']=sum(row['status']=='Complete' for row in result['trades'])
            result['incomplete_option_prices']=len(result['trades'])-result['complete_option_prices']
            result['pnl_tsl_exits']=sum(row['exit_reason']=='P&L TSL' and row['status']=='Complete' for row in result['trades'])
            result['pnl_tsl_unverified']=sum(row['status'].startswith('P&L TSL unverified') for row in result['trades'])
            result['additional_opstra_requests']=0
            return result
    except (OSError,ValueError,KeyError,TypeError):return None
    return None

def calculate_local_backtest(payload):
    cached=prepared_backtest(payload)
    if cached is not None:return cached
    if not isinstance(payload,dict) or not payload.get('fetch_missing',True):return calculate(payload)
    lock_path=ROOT/'checkpoints/history_collector.lock'
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            result=calculate({**payload,'fetch_missing':False})
            result['warning']='Background price collection is running; showing saved prices. '+result.get('warning','')
            return result
        return calculate(payload)

def icecream_saved_comparisons():
    data=json.loads((ROOT/'data/icecream_comparisons.json').read_text())
    extra=ROOT/'data/icecream_pivot_comparisons.json'
    minute=ROOT/'data/icecream_minute_comparisons.json'
    if minute.exists():
        more=json.loads(minute.read_text());data['variants'].extend(more['variants']);data['total']=len(data['variants'])
    if extra.exists():
        additional=json.loads(extra.read_text())
        data['variants']=[*data['variants'],*additional.get('variants',[])]
        data['total']=data.get('total',len(data['variants'])-len(additional.get('variants',[])))+additional.get('total',0)
        data['completed']=len(data['variants'])
    return data


def prepared_icecream_backtest(payload):
    """Use saved scenarios for matching settings and dates, without changing prices."""
    path=ROOT/'data/icecream_comparisons.json'
    if not isinstance(payload,dict) or not path.exists():return None
    try:
        data=icecream_saved_comparisons();start=payload.get('start_date');end=payload.get('end_date')
        if not start or not end or start>end:return None
        defaults={'max_trades':20,'buffer':2,'stop':80,'target':80,'option_position':'buy','pivot_filter':False,'pnl_trail':False,'minute_execution':False,'pnl_activation':1000,'pnl_profit_step':500,'pnl_trail_step':500}
        for variant in data['variants']:
            settings=variant['settings']
            if not (settings['start_date']<=start<=end<=settings['end_date']):continue
            if not all(payload.get(k,default)==settings.get(k,default) for k,default in defaults.items()):continue
            result=dict(variant);result['settings']={**settings,'start_date':start,'end_date':end}
            result['trades']=[row for row in variant['trades'] if start<=row['entry_time'][:10]<=end]
            result['incomplete_option_prices']=sum(row.get('snapshot_status',row['status'])!='Complete' for row in result['trades'])
            result['additional_opstra_requests']=0
            return result
    except (OSError,ValueError,KeyError,TypeError):return None
    return None

def calculate_icecream_local(payload):
    cached=prepared_icecream_backtest(payload)
    if cached is not None and (not payload.get('fetch_missing',False) or not cached['incomplete_option_prices']):return cached
    if not isinstance(payload,dict) or not payload.get('fetch_missing',False):return calculate_icecream(payload)
    lock_path=ROOT/'checkpoints/history_collector.lock'
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            result=calculate_icecream({**payload,'fetch_missing':False})
            result['warning']='Another price collection is running; showing saved prices. '
            return result
        return calculate_icecream(payload)

class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type):
        self.send_response(status); self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
    def do_GET(self):
        parsed=urlparse(self.path);path=parsed.path
        if path == '/api/icecream-comparisons':
            prepared=ROOT/'data/icecream_comparisons.json'
            if not prepared.exists():self.send(404,b'{"error":"No prepared comparisons yet"}','application/json');return
            self.send(200,json.dumps(icecream_saved_comparisons(),allow_nan=False).encode(),'application/json');return
        if path == '/api/prepared-comparisons':
            prepared=ROOT/'site-data/prepared-comparisons.json'
            if not prepared.exists():self.send(404,b'{"error":"No prepared comparisons yet"}','application/json');return
            self.send(200,prepared.read_bytes(),'application/json');return
        if path == '/api/strangle-job':
            job_id=parse_qs(parsed.query).get('id',[''])[0]
            if not re.fullmatch(r'[0-9a-f]{32}',job_id):self.send(400,b'{"error":"Invalid job ID"}','application/json');return
            job_path=JOB_DIR/(job_id+'.json')
            if not job_path.exists():self.send(404,b'{"error":"Job not found"}','application/json');return
            self.send(200,job_path.read_bytes(),'application/json');return
        if path == '/static/gj-logo.png':
            self.send(200,(ROOT/'static/gj-logo.png').read_bytes(),'image/png');return
        if path == '/icecream.html':
            self.send(200,(ROOT/'icecream/index.html').read_bytes(),'text/html; charset=utf-8');return
        if path == '/weekly-strangle.html':
            self.send(200,(ROOT/'weekly_strangle/index.html').read_bytes(),'text/html; charset=utf-8');return
        if path not in ('/', '/index.html'):
            self.send(404,b'Not found','text/plain');return
        self.send(200,(ROOT/'time_machine/index.html').read_bytes(),'text/html; charset=utf-8')
    def do_POST(self):
        if self.path not in ('/api/backtest','/api/strangle','/api/strangle-job','/api/icecream'): self.send(404,b'Not found','text/plain');return
        origin=self.headers.get('Origin','')
        if origin and origin != f'http://127.0.0.1:{self.server.server_port}':
            self.send(403,b'Forbidden','text/plain');return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if length<1 or length>4096:raise ValueError('Invalid request size')
            if self.headers.get_content_type() != 'application/json':raise ValueError('Expected JSON')
            payload=json.loads(self.rfile.read(length))
            if self.path=='/api/strangle-job':
                if not isinstance(payload,dict):raise ValueError('Settings must be an object')
                validate_strangle(payload)
                cached=calculate_strangle(payload)
                if all(entry.get('monitor') is not None and entry['monitor']['missing']==0 for entry in cached['entries']):
                    self.send(200,json.dumps({'result':cached}).encode(),'application/json');return
                job_id=uuid4().hex
                write_job(JOB_DIR/(job_id+'.json'),{'status':'queued','message':'Preparing preview…','params':payload,'requests':0,'saved':0,'unavailable':0})
                (ROOT/'logs').mkdir(exist_ok=True)
                with (ROOT/'logs/strangle_preview.log').open('a') as log:
                    subprocess.Popen([sys.executable,'-u',str(ROOT/'weekly_strangle/preview_job.py'),job_id],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
                self.send(202,json.dumps({'id':job_id}).encode(),'application/json');return
            with LOCK:
                result=(calculate_strangle(payload) if self.path=='/api/strangle' else calculate_icecream_local(payload) if self.path=='/api/icecream' else calculate_local_backtest(payload))
                if self.path=='/api/backtest':save_local_backtest(result)
            self.send(200,json.dumps(result,allow_nan=False).encode(),'application/json')
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as e:
            self.send(400,json.dumps({'error':str(e)}).encode(),'application/json')
        except Exception:
            self.send(500,b'{"error":"Backtest failed. Check the local server output."}','application/json')
            raise

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765);a=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler)
    print(f'Open http://127.0.0.1:{server.server_port}/',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()

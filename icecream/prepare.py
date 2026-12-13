"""Prepare requested comparisons and resume completed results after interruption."""
import fcntl,json,os,tempfile
from pathlib import Path
from icecream.service import calculate
from time_machine.service import ROOT

out=ROOT/'data/icecream_comparisons.json';out.parent.mkdir(exist_ok=True)
jobs=[{'start_date':'2026-11-01','end_date':'2026-12-11','max_trades':n,'buffer':2,'stop':sl,'target':tp,'option_position':position,'fetch_missing':True} for position in ('buy','sell') for n in (2,4,10,20) for sl,tp in ((20,40),(40,40),(80,80))]
results=[]
version=4
if out.exists():
    saved=json.loads(out.read_text())
    for job,result in zip(jobs,saved.get('variants',[]) if saved.get('version')==version else []):
        if any(result['settings'].get(k)!=v for k,v in job.items() if k!='fetch_missing') or result.get('warning'):break
        results.append(result)
with (ROOT/'checkpoints/history_collector.lock').open('a+') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if not results:
        fd,tmp=tempfile.mkstemp(dir=out.parent,prefix='.icecream-')
        with os.fdopen(fd,'w') as f:json.dump({'version':version,'total':len(jobs),'completed':0,'variants':[]},f)
        os.replace(tmp,out)
    for i,job in enumerate(jobs[len(results):],len(results)+1):
        print(f'Starting {i}/{len(jobs)}: {job}',flush=True)
        result=calculate(job);results.append(result)
        fd,tmp=tempfile.mkstemp(dir=out.parent,prefix='.icecream-')
        with os.fdopen(fd,'w') as f:json.dump({'version':version,'total':len(jobs),'completed':len(results),'variants':results},f,allow_nan=False,separators=(',',':'))
        os.replace(tmp,out)
        print(f"Completed {i}/{len(jobs)}: {len(result['trades'])} trades, {result['incomplete_option_prices']} missing. {result['warning']}",flush=True)
        if result['warning']:break

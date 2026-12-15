"""Prepare resumable Ice Cream comparison scenarios for a requested period."""
import argparse,fcntl,json,os,tempfile
from pathlib import Path
from icecream.service import calculate
from time_machine.service import ROOT

VERSION=7

def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.icecream-')
    try:
        with os.fdopen(fd,'w') as f:json.dump(data,f,allow_nan=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def jobs_for(start,end):
    return [{'start_date':start,'end_date':end,'max_trades':n,'buffer':2,'stop':sl,'target':tp,'option_position':position,'fetch_missing':True}
            for position in ('buy','sell') for n in (20,2,4,10) for sl,tp in ((80,80),(80,40),(40,40),(20,40))]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start',default='2026-10-01');parser.add_argument('--end',default='2026-12-11')
    parser.add_argument('--output',type=Path,default=ROOT/'data/icecream_oct_dec.json')
    parser.add_argument('--saved-only',action='store_true',help='Build a preview without fetching')
    args=parser.parse_args()
    out=args.output;out.parent.mkdir(parents=True,exist_ok=True);jobs=jobs_for(args.start,args.end)
    if args.saved_only:jobs=[{**job,'fetch_missing':False} for job in jobs]
    mode='saved' if args.saved_only else 'fetch'
    def matches(job,result):
        actual=result.get('settings',{})
        return not result.get('warning') and all(actual.get(k)==v for k,v in job.items() if k!='fetch_missing')
    results={}
    if out.exists():
        saved=json.loads(out.read_text())
        if saved.get('version') in (6,VERSION) and saved.get('mode')==mode:
            for i,job in enumerate(jobs):
                match=next((r for r in saved.get('variants',[]) if matches(job,r)),None)
                if match is not None:results[i]=match
    with (ROOT/'checkpoints/history_collector.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        def checkpoint():
            save(out,{'version':VERSION,'mode':mode,'total':len(jobs),'completed':len(results),'variants':[results[i] for i in sorted(results)]})
        checkpoint()
        print(f'Reusing {len(results)}/{len(jobs)} prepared comparisons.',flush=True)
        for i,job in enumerate(jobs):
            if i in results:continue
            print(f'Starting {i+1}/{len(jobs)}: {job}',flush=True)
            result=calculate(job);results[i]=result;checkpoint()
            print(f"Completed {len(results)}/{len(jobs)}: {len(result['trades'])} trades, {result['incomplete_option_prices']} missing. {result['warning']}",flush=True)
            if result['warning']:return 1
    return 0

if __name__=='__main__':raise SystemExit(main())

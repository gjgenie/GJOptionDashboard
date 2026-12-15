"""Prepare all four 2026 quarters in descending order."""
import argparse,json,os,subprocess,sys
from pathlib import Path
from icecream.prepare import VERSION,save,jobs_for
from icecream.merge_comparisons import combine
from time_machine.service import ROOT

STATUS=ROOT/'checkpoints/icecream_period_refresh.json'
LOG=ROOT/'logs/icecream_period_refresh.log'
CANONICAL=ROOT/'data/icecream_comparisons.json'


def status(state,phase,message):
    save(STATUS,{'status':state,'phase':phase,'message':message})
    print(f'{state}: {message}',flush=True)


def publish(data):
    save(CANONICAL,data)
    code=subprocess.call([sys.executable,'-u','-m','icecream.export'],cwd=ROOT)
    if code:raise RuntimeError('Could not generate local static report')


def run():
    data_dir=ROOT/'data';data_dir.mkdir(exist_ok=True)
    paths={}
    for phase,start,end in [('oct_dec','2026-10-01','2026-12-11'),('jul_sep','2026-07-01','2026-09-30'),('apr_jun','2026-04-01','2026-06-30'),('jan_mar','2026-01-01','2026-03-31')]:
        path=data_dir/f'icecream_{phase}.json';paths[phase]=path
        status('running',phase,f'Preparing {start} through {end}')
        code=subprocess.call([sys.executable,'-u','-m','icecream.prepare','--start',start,'--end',end,'--output',str(path)],cwd=ROOT)
        if code:
            status('stopped',phase,f'Preparation stopped in {phase}; saved results and existing preview were retained. Check the log.');return code
        data=json.loads(path.read_text())
        if data.get('version')!=VERSION or data.get('completed')!=len(jobs_for(start,end)):raise ValueError('Preparation ended without all scenarios')
    result=json.loads(paths['oct_dec'].read_text())
    for phase in ('jul_sep','apr_jun','jan_mar'):
        result=combine(json.loads(paths[phase].read_text()),result)
    publish(result)
    status('complete','all','January through 11 December prepared; inspect missing snapshot counts.')
    return 0


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--background',action='store_true');args=parser.parse_args()
    os.chdir(ROOT)
    if not args.background:return run()
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open('a') as out:
        child=subprocess.Popen([sys.executable,'-u','-m','icecream.refresh_periods'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,start_new_session=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
    print(f'Ice Cream refresh started (process {child.pid}); log: {LOG}')
    return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,ValueError,RuntimeError) as e:
        status('stopped','error',str(e));raise SystemExit(1)

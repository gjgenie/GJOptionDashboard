"""Prepare the default and requested minute-execution comparisons, resumably."""
import argparse
import fcntl
import json
from icecream.prepare import save
from icecream.service import calculate
from time_machine.service import ROOT


def jobs_for():
    return [dict(start_date='2026-01-01',end_date='2026-12-11',max_trades=20,
                 buffer=2,stop=80,target=target,option_position=position,
                 pivot_filter=pivot,pnl_trail=False,minute_execution=True)
            for pivot,target in ((True,40),(True,80),(False,80))
            for position in ('buy','sell')]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch',action='store_true',help='Retrieve missing exact-contract prices')
    args=parser.parse_args()
    output=ROOT/'data/icecream_minute_comparisons.json'
    progress=ROOT/'data/icecream_minute_progress.json'
    old=json.loads(progress.read_text()).get('variants',[]) if progress.exists() else []
    results=[];jobs=jobs_for()
    with (ROOT/'checkpoints/history_collector.lock').open('a+') as lock:
        if args.fetch:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for i,settings in enumerate(jobs):
            prior=next((r for r in old if all(r['settings'].get(k)==v for k,v in settings.items()) and not r['incomplete_option_prices']),None)
            result=prior or calculate({**settings,'fetch_missing':args.fetch})
            results.append(result)
            save(progress,dict(total=len(jobs),completed=len(results),variants=results))
            print(f"Run {i+1}/{len(jobs)}: {settings['option_position']}, pivot={settings['pivot_filter']}, target={settings['target']}: {len(result['trades'])} trades, {result['incomplete_option_prices']} unverified",flush=True)
            warning=result.get('warning','').lower()
            if args.fetch and any(s in warning for s in ('authentication','authorization failure','session unavailable')):
                print('Collection stopped: provider login required.',flush=True)
                return 1
        save(output,dict(total=len(jobs),completed=len(results),variants=results))
    return 0


if __name__=='__main__':raise SystemExit(main())

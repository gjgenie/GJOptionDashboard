"""Start the historical collector independently and notify when it ends."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
LOG=ROOT/'logs/history_background.log'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start',required=True)
    p.add_argument('--end',required=True)
    p.add_argument('--calendar',default='calendar_sep_nov_2026.csv')
    p.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    args=p.parse_args()
    os.chdir(ROOT)
    command=[sys.executable,'-u','collect_history.py','--start',args.start,'--end',args.end,'--calendar',args.calendar]
    if args.worker:
        code=subprocess.call(command)
        if sys.platform=='darwin':
            message='Collection ended. Open the coverage report for missing minutes.' if code==0 else 'Collection stopped. Open logs/history_background.log for details.'
            try: subprocess.run(['/usr/bin/osascript','-e',f'display notification "{message}" with title "NIFTY historical collection"'],check=False,timeout=10)
            except (OSError,subprocess.SubprocessError):pass
        return code
    LOG.parent.mkdir(parents=True,exist_ok=True)
    with LOG.open('a',encoding='utf-8') as out:
        child=subprocess.Popen([sys.executable,'-u',__file__,'--worker','--start',args.start,'--end',args.end,'--calendar',args.calendar],stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
    print(f'Collector started (process {child.pid}). Progress log: {LOG}')
    return 0

if __name__=='__main__':sys.exit(main())

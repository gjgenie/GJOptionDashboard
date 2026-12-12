"""Prepare the dashboard's standard comparison scenarios using saved and fetched quotes."""
import fcntl
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from time_machine.service import calculate


def main():
    start, end = sys.argv[1:3]
    output = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / 'site-data' / 'prepared-comparisons.json'
    base = {'start_date': start, 'end_date': end, 'risk_reward': 6,
            'buffer_pct': 0.01, 'fetch_missing': True, 'source': 'python',
            'pnl_activation': 1000, 'pnl_profit_step': 500, 'pnl_trail_step': 500}
    scenarios = [dict(trail=True, pnl_trail=False)]
    scenarios += [dict(trail=False, pnl_trail=False, risk_reward=r) for r in range(1, 7)]
    scenarios += [dict(trail=True, pnl_trail=False, buffer_pct=0.02)]
    scenarios += [dict(trail=True, pnl_trail=True, pnl_activation=a) for a in (500, 1000, 2000)]
    scenarios += [dict(trail=False, risk_reward=1, pnl_trail=True, pnl_activation=a,
                       pnl_profit_step=step, pnl_trail_step=step)
                  for a, step in ((500, 500), (1000, 1000), (1000, 500), (2000, 1000), (2000, 500))]
    jobs = [{**base, **scenario, 'operator': operator, 'option_position': position}
            for scenario in scenarios for operator in (False, True) for position in ('buy', 'sell')]
    results = []
    output.parent.mkdir(exist_ok=True)
    with (ROOT / 'checkpoints/history_collector.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for i, settings in enumerate(jobs, 1):
            print(f'Starting {i}/{len(jobs)}: {settings}', flush=True)
            result = calculate(settings)
            results.append(result)
            fd, temporary = tempfile.mkstemp(dir=output.parent, prefix='.comparisons-')
            try:
                with os.fdopen(fd, 'w') as f:
                    json.dump({'start_date': start, 'end_date': end, 'completed': i, 'total': len(jobs), 'variants': results}, f, allow_nan=False)
                    f.flush(); os.fsync(f.fileno())
                os.replace(temporary, output)
            finally:
                if os.path.exists(temporary): os.unlink(temporary)
            print(f'Finished {i}/{len(jobs)}: {len(result["trades"])} trades, '
                  f'{result["incomplete_option_prices"]} incomplete, '
                  f'{result["additional_opstra_requests"]} requests. {result["warning"]}', flush=True)
            if 'stopped' in result['warning'].lower() or 'could not fetch' in result['warning'].lower() or 'session unavailable' in result['warning'].lower():
                print('Stopped after provider/session error; saved snapshots are preserved.', flush=True)
                return 1
    print('Comparison preparation complete.', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())

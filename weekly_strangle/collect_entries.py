"""Retrieve the two review entry chains once, without running a competing collector."""
import fcntl
import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
import sys
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from csv_manager import extract
from opstra_client import Client, StopCollection
from weekly_strangle.service import ENTRY_DAYS, TZ, chain_path, entry_from_chain


def main():
    os.chdir(ROOT)
    config = yaml.safe_load((ROOT/'config.yaml').read_text())
    config['provider']['authorized_access_verified'] = True
    config['provider']['collection_enabled'] = True
    lock_path = ROOT/'checkpoints/history_collector.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a+') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise SystemExit('Historical collector is running; retry after it finishes.')
        client = Client(config)
        for day in ENTRY_DAYS:
            expiry = day + timedelta(days=14)
            moment = datetime(day.year, day.month, day.day, 15, 0, tzinfo=TZ)
            path = chain_path(moment, expiry)
            if path.exists():
                try:
                    entry_from_chain(json.loads(path.read_text()), 1)
                    print(f'{day}: saved entry chain already available')
                    continue
                except (OSError, ValueError, TypeError):
                    pass
            payload = client.fetch(moment, 'NIFTY', expiry)
            if payload is None:
                print(f'{day}: entry chain unavailable'); continue
            try:
                extract(payload, moment, 'NIFTY', expiry, 'ALL')
                entry_from_chain(payload, 1)
            except (ValueError, TypeError, KeyError) as exc:
                print(f'{day}: entry chain incomplete: {exc}'); continue
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.chain-')
            try:
                with os.fdopen(fd, 'w') as f:
                    json.dump(payload, f, allow_nan=False); f.flush(); os.fsync(f.fileno())
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp): os.unlink(tmp)
            print(f'{day}: saved entry chain for expiry {expiry}')


if __name__ == '__main__':
    try: main()
    except (StopCollection, OSError, ValueError) as exc: raise SystemExit(str(exc))

import csv
from pathlib import Path
from datetime import datetime, timezone

FIELDS = 'request_id request_time requested_timestamp trading_date trading_time symbol expiry http_status response_time_ms response_size_bytes strikes_received status retry_number error_message'.split()

def log(path, **entry):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    exists = p.exists() and p.stat().st_size > 0
    entry.setdefault('request_time', datetime.now(timezone.utc).isoformat())
    with p.open('a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, extrasaction='ignore')
        if not exists: writer.writeheader()
        writer.writerow(entry)

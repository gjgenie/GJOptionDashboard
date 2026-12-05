"""Report coverage of the requested December 8 expiry ATM sample."""
import csv
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

DAYS = [date(2026, 12, n) for n in (2, 3, 4)]


def main():
    results, missing = [], []
    for day in DAYS:
        path = Path('data') / '2026-12' / f'NIFTY_ATM_{day}.csv'
        with path.open(newline='', encoding='utf-8') if path.exists() else open('/dev/null') as f:
            rows = list(csv.DictReader(f))
        expected = [datetime(day.year, day.month, day.day, 9, 15, tzinfo=ZoneInfo('Asia/Kolkata')) + timedelta(minutes=i) for i in range(375)]
        grouped = {}
        for row in rows:
            grouped.setdefault(row.get('requested_timestamp'), []).append(row)
        missing_count = 0
        for dt in expected:
            matching = grouped.get(str(int(dt.timestamp())), [])
            if len(matching) != 1:
                missing.append([dt.isoformat(), 'missing' if not matching else 'duplicate'])
                missing_count += 1
        invalid, missing_premiums = 0, 0
        for row in rows:
            if row.get('expiry') != '2026-12-08' or row.get('symbol') != 'NIFTY' or row.get('is_atm') != 'True' or row.get('snapshot_row_count') != '1': invalid += 1
            for key in ('strike.CallLTP','strike.PutLTP'):
                value = row.get(key, '')
                if value in ('', '-'): missing_premiums += 1; continue
                try:
                    value = Decimal(value)
                    if not value.is_finite() or value < 0: invalid += 1
                except InvalidOperation: invalid += 1
        results.append({'date':str(day), 'expected_minutes':375, 'rows':len(rows), 'missing_or_duplicate_minutes':missing_count, 'invalid_fields':invalid, 'missing_premium_values':missing_premiums, 'csv_file':str(path), 'csv_bytes':path.stat().st_size if path.exists() else 0})
    Path('reports').mkdir(exist_ok=True)
    with open('reports/december_verification_missing.csv','w',newline='') as f:
        writer=csv.writer(f); writer.writerow(['requested_time_ist','issue']); writer.writerows(missing)
    with open('reports/december_verification_summary.json','w') as f:
        json.dump({'expiry':'2026-12-08','timezone':'Asia/Kolkata','source_timestamp_available':False,'days':results},f,indent=2)
    print(json.dumps(results,indent=2))

if __name__ == '__main__': main()

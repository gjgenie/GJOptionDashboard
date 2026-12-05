import csv, json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from csv_manager import read, snapshot_key, complete


def validate(config, plan=None):
    groups = defaultdict(list); issues = []; found = set()
    label = '_ATM' if config.get('options', {}).get('strike_mode', 'ALL') == 'ATM' else ''
    pattern = f"*/{config['market']['symbol']}{label}_????-??-??.csv"
    for path in sorted(Path(config['storage']['output_directory']).glob(pattern)):
        for row in read(path):
            try: groups[snapshot_key(row)].append(row)
            except KeyError: issues.append([str(path), '', 'missing identity columns'])
    for key, rows in groups.items():
        found.add(key)
        if not complete(rows): issues.append(['|'.join(key), '', 'incomplete or duplicate strikes'])
        for row in rows:
            for field in ('strike.Strikes', 'strike.CallLTP', 'strike.PutLTP'):
                value = row.get(field, '')
                if value in ('', '-', None):
                    issues.append(['|'.join(key), field, 'missing'])
                    continue
                try:
                    number = Decimal(value)
                    if not number.is_finite() or (field == 'strike.Strikes' and number <= 0) or (field != 'strike.Strikes' and number < 0):
                        issues.append(['|'.join(key), field, 'invalid or negative'])
                except InvalidOperation: issues.append(['|'.join(key), field, 'invalid number'])
        if not rows[0].get('meta.spotPrice'): issues.append(['|'.join(key), 'meta.spotPrice', 'missing; ATM unavailable'])
    missing = []
    if plan is not None:
        for dt, expiry in plan:
            key = (config['market']['symbol'], str(int(dt.timestamp())), expiry.isoformat())
            if key not in found or not complete(groups[key]): missing.append([dt.isoformat(), expiry.isoformat(), '|'.join(key)])
    Path('reports').mkdir(exist_ok=True)
    for path, header, records in [('reports/data_quality_report.csv',['snapshot','field','issue'],issues),('reports/missing_data.csv',['datetime','expiry','snapshot'],missing)]:
        with open(path,'w',newline='') as f:
            w=csv.writer(f); w.writerow(header); w.writerows(records)
    summary={'snapshots':len(groups), 'rows':sum(map(len, groups.values())), 'quality_issues':len(issues), 'missing_snapshots':len(missing), 'planned_coverage_checked':plan is not None}
    Path('reports/collection_summary.json').write_text(json.dumps(summary, indent=2))
    return summary

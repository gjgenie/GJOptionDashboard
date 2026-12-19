"""Export the prepared Ice Cream report for static hosting."""
import hashlib
import json
from pathlib import Path
from icecream.prepare import VERSION, jobs_for

ROOT=Path(__file__).resolve().parent.parent

def main():
    source=ROOT/'data/icecream_comparisons.json'
    payload=source.read_bytes()
    data=json.loads(payload)
    expected=len(jobs_for('2026-01-01','2026-12-11'))
    if data.get('version')!=VERSION or data.get('completed')!=expected or data.get('total')!=expected or len(data.get('variants',[]))!=expected:
        raise ValueError('Expected all completed Ice Cream comparisons using the 15:00 entry cutoff, 15:10 exit and same-candle assumptions')
    for extra in (ROOT/'data/icecream_pivot_comparisons.json',ROOT/'data/icecream_minute_comparisons.json'):
        if extra.exists():
            additional=json.loads(extra.read_text())
            if additional.get('completed')!=additional.get('total') or len(additional.get('variants',[]))!=additional.get('total'):
                raise ValueError('Additional pivot comparisons are incomplete')
            identities={json.dumps(v['settings'],sort_keys=True) for v in data['variants']}
            for variant in additional['variants']:
                identity=json.dumps(variant['settings'],sort_keys=True)
                if identity not in identities:
                    data['variants'].append(variant);identities.add(identity)
            data['total']=data['completed']=len(data['variants'])
            payload=json.dumps(data,allow_nan=False,separators=(',',':')).encode()
    for variant in data['variants']:
        for row in variant['trades']:
            if variant['settings'].get('minute_execution') and (row.get('pnl_approximate') or (row.get('timing_ambiguous') and row.get('option_points') not in ('',None))):
                raise ValueError('Minute execution cannot publish assumed-zero or verified ambiguous P&L')
            unverified=row.get('status','').startswith('P&L TSL unverified') and row.get('option_points')=='' and row.get('option_exit')==''
            if not variant['settings'].get('minute_execution') and row.get('entry_candle')==row.get('exit_candle') and not unverified and (row.get('pnl_approximate') is not True or row.get('option_points')!='0' or row.get('option_exit') not in ('',None)):
                raise ValueError('Same-candle zero must be explicitly marked approximate without fabricating an exit premium')
            if row.get('entry_candle','')[11:16]>='15:00':
                raise ValueError('Entry at or after the 15:00 cutoff found')
            if row.get('exit_reason')=='15:15 exit':
                raise ValueError('Outdated 15:15 exit found')
    output=ROOT/'site-data/icecream-comparisons.json'
    output.write_bytes(payload)
    version=hashlib.sha256(payload).hexdigest()[:16]
    template=(ROOT/'icecream/index.html').read_text()
    if template.count('const publishedMode=false;')!=1:raise ValueError('Unexpected Ice Cream template')
    template=template.replace('const publishedMode=false;','const publishedMode=true;',1)
    template=template.replace("site-data/icecream-comparisons.json'",f"site-data/icecream-comparisons.json?v={version}'",1)
    (ROOT/'icecream.html').write_text(template)
    print(f'Exported {len(data["variants"])} comparisons, report version {version}.')

if __name__=='__main__':main()

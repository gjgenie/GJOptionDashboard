"""Export the prepared Ice Cream report for static hosting."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent

def main():
    source=ROOT/'data/icecream_comparisons.json'
    payload=source.read_bytes()
    data=json.loads(payload)
    if data.get('version')!=4 or data.get('completed')!=24 or data.get('total')!=24 or len(data.get('variants',[]))!=24:
        raise ValueError('Expected 24 completed Ice Cream comparisons using the 15:00 entry cutoff, 15:10 exit and same-candle reporting')
    for variant in data['variants']:
        for row in variant['trades']:
            if row.get('entry_candle')==row.get('exit_candle') and row.get('status')=='Complete':
                raise ValueError('Same-candle results must be marked unverified')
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

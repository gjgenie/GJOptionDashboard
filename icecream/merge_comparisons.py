"""Combine adjacent, independently prepared comparison periods."""
import argparse,json
from datetime import date,timedelta
from pathlib import Path
from icecream.prepare import VERSION,save,jobs_for


def combine(earlier,later):
    expected=len(jobs_for('2026-01-01','2026-12-11'))
    for dataset in (earlier,later):
        if dataset.get('version')!=VERSION or dataset.get('completed')!=expected or dataset.get('total')!=expected or len(dataset.get('variants',[]))!=expected:
            raise ValueError('Both comparison periods must have all scenarios completed')
    if earlier.get('mode')!=later.get('mode'):raise ValueError('Comparison periods must use the same collection mode')
    variants=[]
    for first,second in zip(earlier['variants'],later['variants']):
        a,b=first['settings'],second['settings']
        if date.fromisoformat(a['end_date'])+timedelta(days=1)!=date.fromisoformat(b['start_date']):raise ValueError('Comparison periods are not consecutive')
        if {k:v for k,v in a.items() if k not in ('start_date','end_date')}!={k:v for k,v in b.items() if k not in ('start_date','end_date')}:raise ValueError('Comparison settings do not match')
        trades=first['trades']+second['trades']
        if any(trades[i]['entry_time']>trades[i+1]['entry_time'] for i in range(len(trades)-1)):raise ValueError('Trade order is not chronological')
        variants.append({**second,'settings':{**a,'end_date':b['end_date']},'trades':trades,
                         'incomplete_option_prices':sum(x.get('snapshot_status',x['status'])!='Complete' for x in trades),
                         'additional_opstra_requests':first.get('additional_opstra_requests',0)+second.get('additional_opstra_requests',0),
                         'warning':' '.join(x for x in (first.get('warning'),second.get('warning')) if x)})
    return {'version':VERSION,'mode':earlier.get('mode'),'total':expected,'completed':expected,'variants':variants}


def main():
    p=argparse.ArgumentParser();p.add_argument('earlier',type=Path);p.add_argument('later',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
    data=combine(json.loads(args.earlier.read_text()),json.loads(args.later.read_text()));save(args.output,data)
    print('Merged scenarios:',data['variants'][0]['settings']['start_date'],'through',data['variants'][0]['settings']['end_date'],flush=True)

if __name__=='__main__':main()

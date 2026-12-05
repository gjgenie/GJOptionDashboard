"""Generate an experimental NIFTY Index Time Machine report."""
import argparse, csv, html, json
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
from pathlib import Path
import yaml
from time_machine.strategy import load_5m, run, tradingview_comparison_bars
from time_machine.prices import load_atm, enrich
from opstra_client import Client, StopCollection

FIELDS=['number','reference_candle','signal_candle','entry_candle','direction','entry_time','index_entry','exit_time','index_exit','exit_reason','expiry','option_type','entry_strike','option_entry','option_exit','option_points','entry_spot_difference','exit_spot_difference','status']


def main():
 p=argparse.ArgumentParser();p.add_argument('--fetch-contracts',action='store_true');args=p.parse_args()
 with open('config.yaml') as f:c=yaml.safe_load(f)
 bars=tradingview_comparison_bars(load_5m('data/index_source/NIFTY50_1min_2026-10.csv')+load_5m('data/index_source/NIFTY50_1min_2026-11.csv'));trades,refs=run(bars);trades=[t for t in trades if t['entry_time'].strftime('%Y-%m')=='2026-11']
 client=None
 if args.fetch_contracts:
  c['provider']['authorized_access_verified']=True;c['provider']['collection_enabled']=True;c['api']['request_interval_seconds']=1
  client=Client(c)
 atm=load_atm('data/NIFTY_ATM_2026-11.csv')
 rows,requests=enrich(trades,atm,'calendar_november_2026.csv',client,cache_path='data/time_machine_option_quotes.csv')
 for row in rows:
  for label in ('entry','exit'):
   dt=datetime.fromisoformat(row[label+'_time']).replace(tzinfo=ZoneInfo('Asia/Kolkata'))
   snap=atm.get(int(dt.timestamp()))
   if snap and snap.get('meta.spotPrice') not in ('',None,'-'):
    row[label+'_spot_difference']=str(Decimal(snap['meta.spotPrice'])-Decimal(str(row['index_'+label])))
   else: row[label+'_spot_difference']=''

 Path('reports').mkdir(exist_ok=True)
 with open('reports/time_machine_trades.csv','w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=FIELDS,extrasaction='ignore');w.writeheader();w.writerows(rows)
 complete=sum(r['status']=='Complete' for r in rows)
 details={'candles':len(bars),'reference_candles':len(refs),'candidate_trades':len(rows),'complete_option_prices':complete,'incomplete_option_prices':len(rows)-complete,'additional_opstra_requests':requests,'status':'experimental; TradingView parity not verified'}
 Path('reports/time_machine_summary.json').write_text(json.dumps(details,indent=2))
 def esc(v):return html.escape(str(v))
 def display(v):return '—' if v in ('',None) else esc(v)
 headings=[('Date','entry_time'),('Time candle','reference_candle'),('Breakout candle','signal_candle'),('Entry candle','entry_candle'),('Direction','direction'),('Entry time','entry_time'),('NIFTY entry','index_entry'),('Exit time','exit_time'),('NIFTY exit','index_exit'),('Exit reason','exit_reason'),('Expiry','expiry'),('Type','option_type'),('Strike','entry_strike'),('Entry premium','option_entry'),('Exit premium','option_exit'),('Points','option_points'),('Entry spot Δ','entry_spot_difference'),('Exit spot Δ','exit_spot_difference'),('Data','status')]
 body=[]
 for r in rows:
  values=[]
  for title,key in headings:
   val=r.get(key,'')
   if title=='Date':val=str(val)[:10]
   elif key in ('entry_time','exit_time','signal_candle','reference_candle','entry_candle') and val:val=str(val)[11:16]
   values.append('<td>'+display(val)+'</td>')
  body.append('<tr data-direction="'+esc(r['direction'])+'">'+''.join(values)+'</tr>')
 columns=''.join('<th scope="col">'+esc(title)+'</th>' for title,_ in headings)
 doc='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GJ Index Time Machine — research</title><style>
 :root{font-family:Inter,system-ui,sans-serif;color:#e8edf7;background:#0b1220}*{box-sizing:border-box}body{margin:0}main{max-width:1600px;margin:auto;padding:40px 28px}h1{font-size:2rem;margin:.25rem 0 1rem}p{line-height:1.5;color:#b9c6d9}.eyebrow{color:#6fe5c1;text-transform:uppercase;letter-spacing:.12em;font-weight:700;font-size:.8rem}.intro{max-width:850px}.banner{border:1px solid #8a6a2c;background:#2c2418;border-radius:10px;padding:14px 18px;color:#ffe3a1}.stats{display:flex;gap:14px;flex-wrap:wrap;margin:24px 0}.card{background:#151f30;border:1px solid #29384e;border-radius:10px;padding:16px 22px;min-width:180px}.card strong{display:block;font-size:1.7rem;color:#fff}.card span{color:#b9c6d9}select{background:#172438;border:1px solid #415673;color:#fff;padding:10px;border-radius:8px;font:inherit}.table-wrap{overflow:auto;margin-top:15px;border:1px solid #29384e;border-radius:10px}table{border-collapse:collapse;width:100%;min-width:1600px;background:#101a29;font-size:.9rem}th,td{text-align:left;padding:12px;border-bottom:1px solid #273448;white-space:nowrap}th{color:#a9bcd2;background:#19263a;position:sticky;top:0}a{color:#6fe5c1}small{color:#a9bcd2}footer{margin-top:22px}
 </style></head><body><main><div class="eyebrow">GJ · Research workspace</div><h1>Index Time Machine</h1><p class="intro">NIFTY · five-minute index candles · November 2026 · buy ATM CE on an index BUY, buy ATM PE on an index SELL.</p><p class="banner"><strong>Experimental results.</strong> This Python translation has not yet been reconciled with TradingView. Premiums are historical LTP snapshots; a dash means the original contract price was unavailable.</p><section class="stats" aria-label="Summary"><div class="card"><strong>'''+str(len(rows))+'''</strong><span>Candidate trades</span></div><div class="card"><strong>'''+str(complete)+'''</strong><span>Both premiums available</span></div><div class="card"><strong>'''+str(len(rows)-complete)+'''</strong><span>Incomplete option prices</span></div></section><label for="direction">Direction </label><select id="direction"><option value="">All trades</option><option value="BUY">Index BUY · CE</option><option value="SELL">Index SELL · PE</option></select><div class="table-wrap"><table><thead><tr>'''+columns+'''</tr></thead><tbody>'''+''.join(body)+'''</tbody></table></div><footer><p><a href="time_machine_trades.csv">Download trade CSV</a> · Prices compare the same strike, expiry and option type. Points exclude fees and lot size. Spot Δ is Opstra spot minus the index-candle close.</p><small>Five-minute index candles are derived from a public one-minute OHLC dataset. Requested option timestamps are inferred to represent candle closes; the API does not provide a source timestamp. Confirm the strategy against TradingView before relying on the results.</small></footer></main><script>document.getElementById('direction').addEventListener('change',e=>{for(const r of document.querySelectorAll('tbody tr'))r.hidden=!!e.target.value&&r.dataset.direction!==e.target.value})</script></body></html>'''
 Path('reports/time_machine.html').write_text(doc)
 print(json.dumps(details,indent=2)); print('Report: reports/time_machine.html')

if __name__=='__main__':
 try:main()
 except (StopCollection, OSError, ValueError) as e:raise SystemExit(str(e))

"""Build a read-only GitHub Pages report from local cached backtest data.

This writes files only. Publishing them is a separate action.
"""
import argparse
import csv
import json
from pathlib import Path
from time_machine.service import calculate, ROOT


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Unexpected dashboard template: expected one {old[:40]!r}')
    return text.replace(old, new, 1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start-date',default='2026-11-01')
    p.add_argument('--end-date',default='2026-12-04')
    p.add_argument('--risk-reward',type=float,default=6.0)
    p.add_argument('--buffer-pct',type=float,default=0.01)
    p.add_argument('--fixed-target',action='store_true')
    args=p.parse_args()
    settings={'start_date':args.start_date,'end_date':args.end_date,'trail':not args.fixed_target,
              'risk_reward':args.risk_reward,'buffer_pct':args.buffer_pct,'fetch_missing':False}
    result=calculate(settings)
    result['warning']=''
    output=ROOT/'site-data'; output.mkdir(exist_ok=True)
    (output/'report.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    rows=result['trades']
    keys=['entry_time','entry_candle','direction','expiry','option_type','entry_strike','option_entry','exit_time','exit_candle','exit_reason','option_exit','option_points','lot_size','reference_candle','signal_candle','index_entry','index_exit','status']
    with (output/'trades.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    template=(ROOT/'time_machine/index.html').read_text()
    template=replace_once(template,'<title>GJ Index Time Machine</title>','<title>GJ Index Time Machine · Saved report</title>')
    template=replace_once(template,'NIFTY option backtest · 5-minute index candles · Through 4 December 2026','Saved NIFTY option backtest · 5-minute index candles · Read-only report')
    start=template.index('<div class="layout"><aside')
    end=template.index('<section class="panel"><div class="toolbar">',start)
    template=template[:start]+'''<div class="layout"><aside class="panel settings"><h2>Report filters</h2><form id="settings">
<label class="field" for="startDate">From date<input id="startDate" type="date" required></label>
<label class="field" for="endDate">To date<input id="endDate" type="date" required></label>
<p class="hint" id="reportSettings"></p><button class="button" id="run" type="submit">Apply dates</button>
<p class="status" id="status" role="status" aria-live="polite"></p><p class="hint">This report displays saved results. Strategy settings and prices are updated when a new report is exported.</p>
</form></aside>'''+template[end:]
    a=template.index('async function run(fetchMissing)')
    b=template.index("$('settings').addEventListener",a)
    template=template[:a]+'''let report=null;
async function run(){const btn=$('run');btn.disabled=true;status('Loading saved report…');try{
 if(!report){const response=await fetch('site-data/report.json');if(!response.ok)throw new Error('Saved report unavailable.');report=await response.json();$('startDate').value=report.settings.start_date;$('endDate').value=report.settings.end_date;const s=report.settings;$('reportSettings').textContent=`Saved settings: ${s.trail?'trailing stop':'fixed target'} · risk/reward ${s.risk_reward} · entry buffer ${s.buffer_pct}%`;}
 const start=$('startDate').value,end=$('endDate').value;if(!start||!end||start>end)throw new Error('Choose a valid date range.');
 current=report.trades.filter(r=>String(r.entry_time||'').slice(0,10)>=start&&String(r.entry_time||'').slice(0,10)<=end);currentSettings={...report.settings,start_date:start,end_date:end};page=1;$('download').disabled=false;draw();status(`Showing saved results. ${report.incomplete_option_prices} trade(s) in the full report have incomplete prices.`);
 }catch(e){status(e.message||'Unable to load saved report.',true)}finally{btn.disabled=false}}
'''+template[b:]
    template=replace_once(template,"run($('fetch').checked)","run()")
    template=replace_once(template,'run(false);','run();')
    (ROOT/'index.html').write_text(template)
    print(f'Built index.html and site-data: {len(rows)} trades, {result["incomplete_option_prices"]} incomplete. No Opstra requests made.')
    print('Review these files and confirm rights before publishing the report.')


if __name__=='__main__':main()

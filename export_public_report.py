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
    variants={}
    for position in ('buy','sell'):
        suffix='' if position=='buy' else '_sell'
        for enabled in (False,True):
            result=calculate({**settings,'operator':enabled,'option_position':position})
            result['warning']=''
            variants[('on' if enabled else 'off')+suffix]=result
        if (ROOT/'data/tradingview_trades.csv').exists():
            variants['tradingview'+suffix]=calculate({**settings,'source':'tradingview','option_position':position})
            variants['tradingview'+suffix]['warning']=''
    output=ROOT/'site-data'; output.mkdir(exist_ok=True)
    (output/'report.json').write_text(json.dumps({'variants':variants},ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    keys=['trade_source','operator_mode','option_position','entry_time','entry_candle','direction','expiry','option_type','entry_strike','option_entry','exit_time','exit_candle','exit_reason','option_exit','option_points','lot_size','reference_candle','signal_candle','index_entry','index_exit','status']
    with (output/'trades.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore');writer.writeheader()
        for mode, report in variants.items():
            imported=mode.startswith('tradingview')
            writer.writerows({'trade_source':'tradingview' if imported else 'python','operator_mode':'' if imported else mode.split('_')[0],**row} for row in report['trades'])
    template=(ROOT/'time_machine/index.html').read_text()
    template=replace_once(template,'<title>GJ Index Time Machine</title>','<title>GJ Index Time Machine · Saved report</title>')
    template=replace_once(template,'NIFTY option backtest · 5-minute index candles · Through 4 December 2026','Saved NIFTY option backtest · 5-minute index candles · Read-only report')
    start=template.index('<div class="layout"><aside')
    end=template.index('<section class="panel"><div class="toolbar">',start)
    template=template[:start]+'''<div class="layout"><aside class="panel settings"><h2>Report filters</h2><form id="settings">
<label class="field" for="tradeSource">Trade source<select id="tradeSource"><option value="python">Python backtest</option><option value="tradingview">TradingView import · 1–4 Dec</option></select><span class="hint">TradingView mode uses uploaded trade fills; Python mode calculates its own trades.</span></label>
<label class="field" for="optionPosition">Option position<select id="optionPosition"><option value="buy">Option Buying</option><option value="sell">Option Selling</option></select><span class="hint">Buying: BUY → CE, SELL → PE. Selling: BUY → PE, SELL → CE.</span></label>
<label class="field" for="startDate">From date<input id="startDate" type="date" required></label>
<label class="field" for="endDate">To date<input id="endDate" type="date" required></label>
<label class="check"><input id="operator" type="checkbox"><span><strong>Enable Operator Mode</strong><span class="hint">Switches between saved backtests. The strategy translation is not TradingView-verified.</span></span></label>
<label class="field" for="savedReward">Fixed risk : reward<input id="savedReward" type="text" readonly value="—"><span class="hint" id="savedRewardHint">Saved setting; not editable in this report.</span></label>
<label class="field" for="savedBuffer">Entry buffer (%)<input id="savedBuffer" type="text" readonly value="—"><span class="hint">Saved setting; not editable in this report.</span></label>
<p class="hint" id="reportSettings"></p><button class="button" id="run" type="submit">Apply dates</button>
<p class="status" id="status" role="status" aria-live="polite"></p><p class="hint">This report displays saved results. Strategy settings and prices are updated when a new report is exported.</p>
</form></aside>'''+template[end:]
    a=template.index('async function run(fetchMissing)')
    b=template.index("$('settings').addEventListener",a)
    template=template[:a]+'''let report=null;
async function run(){const btn=$('run');btn.disabled=true;status('Loading saved report…');try{
 if(!report){const response=await fetch('site-data/report.json');if(!response.ok)throw new Error('Saved report unavailable.');report=await response.json();const s=report.variants.off.settings;$('startDate').value=s.start_date;$('endDate').value=s.end_date;$('reportSettings').textContent=`Saved settings: ${s.trail?'trailing stop':'fixed target'} · risk/reward ${s.risk_reward} · entry buffer ${s.buffer_pct}%`;}
 const start=$('startDate').value,end=$('endDate').value;if(!start||!end||start>end)throw new Error('Choose a valid date range.');
 const imported=$('tradeSource').value==='tradingview';const key=(imported?'tradingview':$('operator').checked?'on':'off')+($('optionPosition').value==='sell'?'_sell':'');const selected=report.variants[key];if(!selected)throw new Error('No TradingView import is available in this report.');const s=selected.settings;$('savedReward').value=imported?'Not provided':s.risk_reward;$('savedBuffer').value=imported?'Not provided':s.buffer_pct;$('savedRewardHint').textContent=imported?'Not included in the TradingView CSV.':s.trail?'Saved setting; fixed target is inactive while trailing stop is on.':'Saved setting; fixed target is active.';$('reportSettings').textContent=imported?'TradingView export: strategy settings are not included in the CSV.':`Saved settings: ${s.trail?'trailing stop':'fixed target'}.`;current=selected.trades.filter(r=>String(r.entry_time||'').slice(0,10)>=start&&String(r.entry_time||'').slice(0,10)<=end);currentSettings={...selected.settings,start_date:start,end_date:end};page=1;$('download').disabled=false;draw();status(`Showing saved results. ${selected.incomplete_option_prices} trade(s) in this full report have incomplete prices.`);
 }catch(e){status(e.message||'Unable to load saved report.',true)}finally{btn.disabled=false}}
'''+template[b:]
    template=replace_once(template,"run($('fetch').checked)","run()")
    template=replace_once(template,"$('direction').addEventListener('change',", "$('optionPosition').addEventListener('change',run);$('tradeSource').addEventListener('change',()=>{$('operator').disabled=$('tradeSource').value==='tradingview';run()});$('direction').addEventListener('change',")
    template=replace_once(template,"$('direction').addEventListener('change',", "$('operator').addEventListener('change',run);$('direction').addEventListener('change',")
    template=replace_once(template,'run(false);','run();')
    template=replace_once(template,'</style>', 'input[readonly]{font:inherit;border-radius:7px;border:1px solid #c8d8e5;padding:9px 10px;background:#f5f8fb;color:#21394e}</style>')
    (ROOT/'index.html').write_text(template)
    for mode, result in variants.items():
        print(f'Operator {mode}: {len(result["trades"])} trades, {result["incomplete_option_prices"]} incomplete.')
    print('Built index.html and site-data. No Opstra requests made.')
    print('Review these files and confirm rights before publishing the report.')


if __name__=='__main__':main()

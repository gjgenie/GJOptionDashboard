"""Build a GitHub Pages report from local cached backtest data.

This writes files only. Publishing them is a separate action.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from time_machine.service import calculate, ROOT
from weekly_strangle.service import calculate as calculate_strangle
from weekly_strangle.static_export import snapshot_bundle


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Unexpected dashboard template: expected one {old[:40]!r}')
    return text.replace(old, new, 1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start-date',default='2026-01-01')
    p.add_argument('--end-date',default='2026-12-04')
    p.add_argument('--risk-reward',type=float,default=6.0)
    p.add_argument('--buffer-pct',type=float,default=0.01)
    p.add_argument('--pnl-activation',type=float,default=1000.0)
    p.add_argument('--pnl-profit-step',type=float,default=500.0)
    p.add_argument('--pnl-trail-step',type=float,default=500.0)
    p.add_argument('--fixed-target',action='store_true')
    p.add_argument('--reuse-existing',action='store_true',help='Preserve existing published combinations and add risk-management results')
    p.add_argument('--index-only',action='store_true',help='Leave the weekly strangle export unchanged')
    p.add_argument('--hedge-december',action='store_true',help='Preserve published results and add the December 1–16 hedge trial')
    p.add_argument('--pivot-defaults',action='store_true',help='Add standard pivot entry-filter results for the baseline buying, selling and hedge settings')
    p.add_argument('--prepared',action='store_true',help='Publish completed prepared comparisons for the requested date range')
    p.add_argument('--refresh-incomplete-through',help='Recalculate saved combinations with incomplete trades on or before this date')
    args=p.parse_args()
    if args.hedge_december and not (args.reuse_existing and args.index_only):
        p.error('--hedge-december requires --reuse-existing and --index-only')
    settings={'start_date':args.start_date,'end_date':args.end_date,'trail':not args.fixed_target,
              'risk_reward':args.risk_reward,'buffer_pct':args.buffer_pct,'fetch_missing':False}
    variants={}
    if args.prepared:
        prepared=json.loads((ROOT/'site-data/prepared-comparisons.json').read_text())
        if (prepared.get('start_date'),prepared.get('end_date')) != (args.start_date,args.end_date) or prepared.get('completed') != prepared.get('total') or len(prepared.get('variants',[])) != prepared.get('total'):
            p.error('Prepared comparisons are incomplete or the date range differs')
        variants={f'prepared_{i}':result for i,result in enumerate(prepared['variants'])}
        variants['off']=prepared['variants'][0]
    if args.reuse_existing:
        variants=json.loads((ROOT/'site-data/report.json').read_text())['variants']
        baseline=variants['off']['settings']
        if baseline['start_date'] != args.start_date or baseline['end_date'] != args.end_date:
            p.error('Existing report date range differs from the requested range')
    for position in (() if args.reuse_existing or args.prepared else ('buy','sell')):
        suffix='' if position=='buy' else '_sell'
        for enabled in (False,True):
            for pnl_enabled in (False,True):
                result=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':pnl_enabled,'pnl_activation':args.pnl_activation,'pnl_profit_step':args.pnl_profit_step,'pnl_trail_step':args.pnl_trail_step})
                variants[('on' if enabled else 'off')+suffix+('_pnl' if pnl_enabled else '')]=result
            variants[f"{'on' if enabled else 'off'}{suffix}_pnl_2000"]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':2000,'pnl_profit_step':500,'pnl_trail_step':500})
            variants[f"{'on' if enabled else 'off'}{suffix}_pnl_2000_1000"]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':2000,'pnl_profit_step':1000,'pnl_trail_step':1000})
            variants[f"{'on' if enabled else 'off'}{suffix}_pnl_1000_1000"]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':1000,'pnl_profit_step':1000,'pnl_trail_step':1000})
            variants[f"{'on' if enabled else 'off'}{suffix}_pnl_500"]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':500,'pnl_profit_step':500,'pnl_trail_step':500})
            for activation in (1500,2500):
                variants[f"{'on' if enabled else 'off'}{suffix}_pnl_{activation}"]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':activation,'pnl_profit_step':500,'pnl_trail_step':500})
            variants[f"{'on' if enabled else 'off'}{suffix}_buffer_002"]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':False,'buffer_pct':0.02})
        for enabled in (False,True):
            for reward in range(1,7):
                variants[f"fixed_{'on' if enabled else 'off'}{suffix}_rr{reward}"]=calculate({**settings,'trail':False,'risk_reward':reward,'operator':enabled,'option_position':position,'pnl_trail':False,'pnl_activation':args.pnl_activation,'pnl_profit_step':args.pnl_profit_step,'pnl_trail_step':args.pnl_trail_step})
            for activation,step in ((500,500),(1000,1000),(1000,500),(1500,500),(2000,1000),(2000,500),(2500,500)):
                key=f"fixed_{'on' if enabled else 'off'}{suffix}_rr1_pnl_{activation}_{step}_{step}"
                variants[key]=calculate({**settings,'trail':False,'risk_reward':1,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':activation,'pnl_profit_step':step,'pnl_trail_step':step})
        if (ROOT/'data/tradingview_trades.csv').exists():
            variants['tradingview'+suffix]=calculate({**settings,'source':'tradingview','option_position':position})
            variants['tradingview'+suffix]['warning']=''
    if args.reuse_existing and not args.hedge_december:
        for position in ('buy','sell'):
            suffix='' if position=='buy' else '_sell'
            for enabled in (False,True):
                key=f"{'on' if enabled else 'off'}{suffix}_pnl_2000_1000"
                if key not in variants:
                    variants[key]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':True,'pnl_activation':2000,'pnl_profit_step':1000,'pnl_trail_step':1000})
    for position in (() if args.prepared or args.hedge_december else ('buy','sell')):
        for enabled in (False,True):
            for pnl_enabled in (False,True):
                key=f'risk_{position}_operator_{int(enabled)}_pnl_{int(pnl_enabled)}'
                if not args.reuse_existing or key not in variants:
                    variants[key]=calculate({**settings,'operator':enabled,'option_position':position,'pnl_trail':pnl_enabled,'risk_management':True,'pnl_activation':args.pnl_activation,'pnl_profit_step':args.pnl_profit_step,'pnl_trail_step':args.pnl_trail_step})
    saved_runs={}
    for path in sorted((ROOT/'data'/'time_machine_saved_runs').glob('*.json')):
        try:
            result=json.loads(path.read_text())
            if isinstance(result.get('settings'),dict) and isinstance(result.get('trades'),list):
                if args.hedge_december:continue
                saved_runs['local_'+path.stem]=result
        except (OSError,ValueError,TypeError):
            raise ValueError(f'Unable to read saved backtest {path.name}')
    previous_local={key:value for key,value in variants.items() if key.startswith('local_')}
    published={key:value for key,value in variants.items() if not key.startswith('local_')}
    variants={**published,**previous_local,**saved_runs} if args.prepared else {**previous_local,**saved_runs,**published}
    if args.hedge_december:
        variants['hedge_december']=calculate({'option_position':'hedge','hedge_pct':20,
            'start_date':'2026-12-01','end_date':'2026-12-16','fetch_missing':False})
    if args.refresh_incomplete_through:
        for key, result in list(variants.items()):
            if any(row.get('entry_time','')[:10] <= args.refresh_incomplete_through and row.get('status') != 'Complete' for row in result['trades']):
                print(f'Refreshing {key} using saved prices...',flush=True)
                variants[key]=calculate({**result['settings'],'fetch_missing':False})
    if args.pivot_defaults:
        baseline=variants['off']['settings']
        for position in ('buy','sell','hedge'):
            for operator in (False,True):
                pivot_settings={**baseline,'option_position':position,'operator':operator,'pivot_filter':True,'pnl_trail':False,'risk_management':False,'fetch_missing':False}
                if position=='hedge':pivot_settings.update(start_date='2026-12-01',end_date='2026-12-16',hedge_pct=20)
                variants[f'pivot_{position}_{int(operator)}']=calculate(pivot_settings)
    output=ROOT/'site-data'; output.mkdir(exist_ok=True)
    (output/'report.json').write_text(json.dumps({'variants':variants},ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    report_version=hashlib.sha256((output/'report.json').read_bytes()).hexdigest()[:16]
    keys=['trade_source','operator_mode','option_position','trail','risk_reward','buffer_pct','pnl_trail','risk_management','pnl_activation','pnl_profit_step','pnl_trail_step','entry_time','entry_candle','direction','expiry','option_type','entry_strike','option_entry','exit_time','exit_candle','exit_reason','option_exit','option_points','lot_size','reference_candle','signal_candle','index_entry','index_exit','risk_limit','short_entry','short_exit','short_points','hedge_strike','hedge_entry','hedge_exit','hedge_points','hedge_target','hedge_pct','hedge_actual_pct','pivot_filter','pivot_source_date','pivot_p','pivot_r1','pivot_s1','status']
    csv_name='hedge-december.csv' if args.hedge_december else 'trades.csv'
    with (output/csv_name).open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore',lineterminator='\n');writer.writeheader()
        for mode, report in variants.items():
            if args.hedge_december and mode!='hedge_december':continue
            imported=mode.startswith('tradingview')
            writer.writerows({'trade_source':'tradingview' if imported else 'python','operator_mode':'' if imported else ('on' if report['settings']['operator'] else 'off'),**{k:report['settings'].get(k,'') for k in ('pivot_filter','trail','risk_reward','buffer_pct','pnl_trail','risk_management','pnl_activation','pnl_profit_step','pnl_trail_step')},**row} for row in report['trades'])
    template=(ROOT/'time_machine/index.html').read_text()
    template=replace_once(template,'<title>GJ Index Time Machine</title>','<title>GJ Index Time Machine · Saved report</title>')
    template=replace_once(template,'NIFTY option backtest · 5-minute index candles · Saved historical snapshots','Saved NIFTY option backtest · 5-minute index candles')
    start=template.index('<div class="layout"><aside')
    end=template.index('<section class="panel"><nav class="report-tabs"',start)
    template=template[:start]+'''<div class="layout"><aside class="panel settings"><h2>Report filters</h2><form id="settings">
<input id="tradeSource" type="hidden" value="python">
<div class="filter-group"><p class="filter-heading">Trade setup</p><label class="field" for="optionPosition">Option<select id="optionPosition"><option value="buy">Buying</option><option value="sell">Selling</option><option value="hedge">Hedging</option></select></label>
<div id="hedgeSettings" hidden><label class="field" for="hedgePct" style="margin-top:13px">Hedge premium (%)<input id="hedgePct" type="number" value="20" min="0.1" max="99.9" step="0.1" required></label><span class="hint">Published trial: 1–16 December 2026, 20% hedge, index TSL on, Operator Mode off. Both legs use the same expiry and close together. Available through the last saved index candle; see report status.</span></div>
<fieldset class="weekday-filter"><legend>Weekdays</legend><div class="weekday-options"><label><input type="checkbox" name="weekday" value="1" checked> Mon</label><label><input type="checkbox" name="weekday" value="2" checked> Tue</label><label><input type="checkbox" name="weekday" value="3" checked> Wed</label><label><input type="checkbox" name="weekday" value="4" checked> Thu</label><label><input type="checkbox" name="weekday" value="5" checked> Fri</label></div><small>Filter by trade entry day · applies on Run backtest</small></fieldset><div class="date-row"><label class="field" for="startDate">From<input id="startDate" type="date" required></label><label class="field" for="endDate">To<input id="endDate" type="date" required></label></div>
</div><div class="filter-group"><p class="filter-heading">Strategy</p><div class="switch-list">
<label class="check"><input id="savedTrail" type="checkbox" checked><strong>Enable TSL</strong></label>
<label class="check"><input id="pivotFilter" type="checkbox"><strong>Standard Pivot Filter · BUY &gt; R1 / SELL &lt; S1</strong></label><span class="hint">Daily levels use the previous complete trading session. Compare the NIFTY entry candle close with R1/S1.</span>
<label class="check"><input id="operator" type="checkbox"><strong>Enable Operator Mode</strong></label>
<label class="check"><input id="pnlTrail" type="checkbox"><strong>Enable P&amp;L TSL</strong></label>
<label class="check"><input id="riskManagement" type="checkbox"><strong>Enable risk management</strong></label>
</div></div><div class="filter-group"><p class="filter-heading">Parameters</p><div class="value-grid">
<label class="field" for="savedReward">Risk : reward<input id="savedReward" type="number" min="0" step="any" required></label>
<label class="field" for="savedBuffer">Entry buffer (%)<input id="savedBuffer" type="number" min="0" step="any" required></label>
<label class="field" for="savedPnlActivation">Activate at (₹)<input id="savedPnlActivation" type="number" disabled min="500" step="500" required></label>
<label class="field" for="savedPnlProfitStep">Profit increase (₹)<input id="savedPnlProfitStep" type="number" disabled min="500" step="500" required></label>
<label class="field" for="savedPnlTrailStep">Increase TSL by (₹)<input id="savedPnlTrailStep" type="number" disabled min="500" step="500" required></label>
</div></div>
<button class="button" id="run" type="submit">Run backtest</button>
<p class="status" id="status" role="status" aria-live="polite"></p>
</form></aside>'''+template[end:]
    a=template.index('async function run(fetchMissing)')
    b=template.index("$('settings').addEventListener",a)
    template=template[:a]+'''let report=null, appliedDirection='';
const parameters=[['savedReward','risk_reward'],['savedBuffer','buffer_pct'],['savedPnlActivation','pnl_activation'],['savedPnlProfitStep','pnl_profit_step'],['savedPnlTrailStep','pnl_trail_step']];
async function run(){const btn=$('run');const controls=[...document.querySelectorAll('#settings input,#settings select,#direction')].map(el=>[el,el.disabled]);appliedDirection=$('direction').value;appliedWeekdays=selectedWeekdays();for(const [el] of controls)el.disabled=true;btn.disabled=true;status('Loading saved report…');try{
 if(!report){const response=await fetch('site-data/report.json');if(!response.ok)throw new Error('Saved report unavailable.');report=await response.json();}
 const start=$('startDate').value,end=$('endDate').value;if(!start||!end||start>end)throw new Error('Choose a valid date range.');
 const selected=Object.values(report.variants).find(v=>{const s=v.settings;return s.source==='python'&&start>=s.start_date&&end<=s.end_date&&s.trail===$('savedTrail').checked&&s.operator===$('operator').checked&&s.option_position===$('optionPosition').value&&(s.option_position!=='hedge'||Number(s.hedge_pct)===Number($('hedgePct').value))&&!!s.pivot_filter===$('pivotFilter').checked&&s.pnl_trail===$('pnlTrail').checked&&!!s.risk_management===$('riskManagement').checked&&parameters.every(([id,name])=>!s.pnl_trail&&name.startsWith('pnl_')||($(id).value!==''&&$(id).validity.valid&&Number($(id).value)===Number(s[name])))});if(!selected)throw new Error('Results for these settings or dates are not available. Please contact the admin to run the backtest locally and publish the report.');current=selected.trades.filter(r=>String(r.entry_time||'').slice(0,10)>=start&&String(r.entry_time||'').slice(0,10)<=end);currentSettings={...selected.settings,start_date:start,end_date:end};$('logTitle').textContent=selected.settings.option_position==='hedge'?'Hedged option trade log':'Option trade log';$('logHint').textContent=selected.settings.option_position==='hedge'?'Both original contracts close together. Entry is net credit; exit is net debit. Results combine both legs, before charges and slippage.':'Entry and exit use the same strike, expiry and option type.';comparisonResults.clear();for(const variant of Object.values(report.variants)){const vs=variant.settings;if(vs.source==='python'&&start>=vs.start_date&&end<=vs.end_date)rememberResult({...vs,start_date:start,end_date:end},variant.trades.filter(r=>String(r.entry_time||'').slice(0,10)>=start&&String(r.entry_time||'').slice(0,10)<=end));}page=1;$('download').disabled=false;draw();const incomplete=filtered(current).filter(r=>r.status!=='Complete').length;status(`Showing saved results. ${incomplete} trade(s) in the selected range have incomplete prices.`+(selected.warning?' '+selected.warning:''),!!incomplete||!!selected.warning);
 }catch(e){current=[];currentSettings={};page=1;$('download').disabled=true;draw();for(const id of ['trades','wins','losses','accuracy','points','pnl'])$(id).textContent='—';body.rows[0].cells[0].textContent='Results are unavailable for this selection.';status(e.message||'Unable to load saved report.',true)}finally{for(const [el,disabled] of controls)el.disabled=disabled;btn.disabled=false}}
'''+template[b:]
    template=replace_once(template,"run($('fetch').checked)","run()")
    template=replace_once(template,"fetch('site-data/report.json')",f"fetch('site-data/report.json?v={report_version}')")
    template=replace_once(template,"['pnlActivation','pnlProfitStep','pnlTrailStep']","['savedPnlActivation','savedPnlProfitStep','savedPnlTrailStep']")
    template=replace_once(template,"$('optionPosition').addEventListener('change',()=>{syncHedgeMode();if($('optionPosition').value==='hedge'){document.querySelector('[data-view=tradeView]').click();run(false)}});","$('optionPosition').addEventListener('change',syncHedgeMode);")
    template=replace_once(template,"$('direction').addEventListener('change',()=>{page=1;draw()});","$('direction').addEventListener('change',pendingSettings);")
    # Grid, summaries and downloads keep the direction from the submitted run.
    template=template.replace("!$('direction').value||r.direction===$('direction').value","!appliedDirection||r.direction===appliedDirection")
    defaults=json.dumps(variants['off']['settings'],allow_nan=False,separators=(',',':'))
    initialization="const initialSettings="+defaults+";for(const [id,key] of parameters)$(id).value=initialSettings[key];if(!query.has('from')&&$('optionPosition').value!=='hedge')$('startDate').value=initialSettings.start_date;if(!query.has('to')&&$('optionPosition').value!=='hedge')$('endDate').value=initialSettings.end_date;function pendingSettings(){status('Settings changed. Click Run backtest to apply them.')} $('settings').addEventListener('input',pendingSettings);$('settings').addEventListener('change',pendingSettings);status('Choose settings, then click Run backtest.');"
    template=replace_once(template,'run(false);',initialization)
    template=replace_once(template,'Preparing saved results…','Choose settings, then click Run backtest.')
    template=replace_once(template,"if(hedge){previousDates=","if(hedge){$('savedTrail').checked=true;$('operator').checked=false;$('savedReward').value=6;$('savedBuffer').value=0.01;$('hedgePct').value=20;previousDates=")
    template=replace_once(template,'id="compareRun" hidden>Calculate comparisons', 'id="compareRun" hidden disabled>Calculate comparisons')
    template=replace_once(template,'Calculations use saved prices only; they do not fetch missing quotes. Run additional settings to add them to this session.', 'Showing published combinations only. Ask the admin to run and publish additional settings.')
    template=replace_once(template,'Comparison results are not available for this option position yet.', 'No published comparisons for this option position. Ask the admin to publish them.')
    template=replace_once(template,'</style>', '.settings input:disabled:not([type=checkbox]){background:#f4f8f8;color:#526b77;opacity:1;cursor:not-allowed}</style>')
    (ROOT/'index.html').write_text(template)
    if args.index_only:
        print('Built index.html and site-data from saved prices. No Opstra requests made.')
        return
    # The public page can recalculate locally in the browser from these saved chains.
    strangle = calculate_strangle({})
    (output/'strangle.json').write_text(json.dumps(strangle,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    snapshots = snapshot_bundle()
    (output/'strangle-snapshots.json').write_text(json.dumps(snapshots,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    page=(ROOT/'weekly_strangle/index.html').read_text()
    start=page.index('async function showCached()')
    end=page.index('</script></body></html>',start)
    page=page[:start]+(ROOT/'weekly_strangle/static_preview.js').read_text()+page[end:]
    (ROOT/'weekly-strangle.html').write_text(page)
    print(f"Exported {len(snapshots['chains'])} saved strangle snapshots.")
    for mode, result in variants.items():
        print(f'Operator {mode}: {len(result["trades"])} trades, {result["incomplete_option_prices"]} incomplete.')
    print('Built index.html and site-data. No Opstra requests made.')
    print('Review these files and confirm rights before publishing the report.')


if __name__=='__main__':main()

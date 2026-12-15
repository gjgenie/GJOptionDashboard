/* Static GitHub Pages replay: exact saved chain snapshots only, no Opstra requests. */
function calculateSaved(settings, bundle) {
  const symbol = String(settings.underlying || '').trim().toUpperCase();
  if (symbol !== 'NIFTY') throw Error('Only NIFTY snapshots are available. Contact the admin for another underlying.');
  if (!Number.isInteger(settings.lots) || settings.lots < 1 || settings.lots > 100) throw Error('Lots must be a whole number between 1 and 100.');
  if (![1, 2].includes(settings.expiry_offset)) throw Error('Only the next two supported expiries are available.');
  for (const key of ['sl_before', 'target_before', 'sl_after', 'target_after']) {
    if (!Number.isFinite(settings[key]) || Math.abs(settings[key]) > 1000000000) throw Error('Invalid stop loss or target.');
  }
  if (settings.sl_before >= 0 || settings.sl_after >= 0 || settings.target_before <= 0 || settings.target_after <= 0) throw Error('Stop losses must be negative and targets must be positive.');
  if (!/^\d\d:\d\d$/.test(settings.entry_time) || settings.entry_time < '09:15' || settings.entry_time > '15:15') throw Error('Entry time must be between 09:15 and 15:15 IST.');
  const chains = bundle.chains;
  const number = x => x === null || x === undefined || x === '' || !Number.isFinite(Number(x)) ? null : Number(x);
  const istParts = ts => new Date((ts + 19800) * 1000).toISOString();
  const asTime = ts => istParts(ts).slice(0, 19) + '+05:30';
  const stamp = (day, clock) => Date.parse(`${day}T${clock}:00+05:30`) / 1000;
  const end = Date.parse(bundle.review_until) / 1000;
  if (!Number.isFinite(end)) throw Error('The published review cutoff is unavailable. Please contact the admin.');
  const calendar = ['2026-10-06','2026-10-13','2026-10-19','2026-10-27','2026-11-03','2026-11-09','2026-11-17','2026-11-23','2026-12-01','2026-12-08','2026-12-15','2026-12-22','2026-12-29'];
  const days = settings.review_period === 'oct_nov' ? calendar.slice(0,8) : ['2026-12-01','2026-12-08','2026-12-15'];
  const entries = days.map(day => {
    const expiry = calendar[calendar.indexOf(day) + settings.expiry_offset];
    const start = stamp(day, settings.entry_time);
    const trade = {entry_date:day, entry_time:settings.entry_time+' IST', expiry, status:'Entry data unavailable', result:null,
      detail:`The exact ${settings.entry_time} chain for the selected expiry is not published. Ask the admin to fetch it locally and update the report.`};
    const chain = chains[`${start}_${expiry}`];
    if (!chain) return trade;
    try {
      const spot = number(chain[0]), lot = number(chain[1]);
      if (spot === null || spot <= 0 || lot === null || lot <= 0 || !Number.isInteger(lot)) throw Error('Spot or contract lot size unavailable. Ask the admin to update the report.');
      const rows = new Map();
      for (const row of chain[2]) {
        const strike = number(row[0]);
        if (strike === null || strike <= 0) continue;
        if (rows.has(strike)) throw Error('Duplicate strikes in option chain.');
        rows.set(strike, row);
      }
      const strikes = [...rows.keys()].sort((a,b) => a-b);
      const upper = strikes.find(x => x > spot), lower = strikes.filter(x => x < spot).pop();
      if (upper === undefined || lower === undefined) throw Error('Reference strikes unavailable.');
      const ceRef = number(rows.get(upper)[1]), peRef = number(rows.get(lower)[2]);
      if (ceRef === null || peRef === null || ceRef < 0 || peRef < 0) throw Error('Reference premiums unavailable.');
      const total = ceRef + peRef;
      const nearest = target => strikes.reduce((best,x) => Math.abs(x-target) < Math.abs(best-target) ? x : best);
      const ceStrike = nearest(spot+total), peStrike = nearest(spot-total);
      const ceEntry = number(rows.get(ceStrike)[1]), peEntry = number(rows.get(peStrike)[2]);
      if (ceEntry === null || peEntry === null || ceEntry < 0 || peEntry < 0) throw Error('Selling premiums unavailable.');
      Object.assign(trade, {spot,lot_size:lot,quantity:lot*settings.lots,reference_ce:upper,reference_pe:lower,
        reference_ce_premium:ceRef,reference_pe_premium:peRef,reference_total:total,raw_ce:spot+total,raw_pe:spot-total,
        ce_strike:ceStrike,pe_strike:peStrike,ce_entry:ceEntry,pe_entry:peEntry});
      let missing=0, observed=0, last=null, exit=null;
      for (let ts=start; ts<=end && istParts(ts).slice(0,10)<=expiry; ts+=60) {
        const iso=istParts(ts), clock=iso.slice(11,16), dow=new Date((ts+19800)*1000).getUTCDay();
        if (dow===0 || dow===6 || (bundle.closed_days||[]).includes(iso.slice(0,10)) || clock<'09:16' || clock>'15:15') continue;
        const snapshot=chains[`${ts}_${expiry}`];
        const savedRows = new Map(snapshot ? snapshot[2].map(r => [number(r[0]),r]) : []);
        const ce = number(savedRows.get(ceStrike)?.[1]), pe = number(savedRows.get(peStrike)?.[2]);
        if (ce===null || pe===null || ce<0 || pe<0) { missing++; continue; }
        observed++;
        // Prices in the stored option chains are decimal values; remove binary floating-point noise.
        const pnl = Math.round(((ceEntry-ce)+(peEntry-pe))*trade.quantity*1000000)/1000000;
        last={time:asTime(ts),ce,pe,pnl};
        const later=clock>='15:00';
        const reason=pnl <= settings[later?'sl_after':'sl_before'] ? 'Stop loss' : pnl >= settings[later?'target_after':'target_before'] ? 'Target' : null;
        if (reason) { exit={...last,reason,verified:missing===0}; break; }
      }
      trade.monitor={status:missing?'Unverified':exit?'Closed':'Open',exit,observed,missing,last};
      trade.status=trade.monitor.status;
      trade.detail=missing ? 'Exit and P&L cannot be verified while earlier minute snapshots are missing. Ask the admin to fetch them locally and update the report.' : 'Prices are historical snapshots; actual fills and source timestamps are not verified.';
    } catch (error) { trade.detail=error.message; }
    return trade;
  });
  return {entries, review_until:bundle.review_until};
}

if (typeof module !== 'undefined' && module.exports) module.exports = {calculateSaved};
if (typeof document !== 'undefined') {
  let publishedSnapshots;
  function getInputs(){return {...Object.fromEntries(fields.map(id=>[id,Number($(id).value)])),entry_time:$('entry_time').value,underlying:$('underlying').value,review_period:$('review_period').value};}
  async function run(){
    $('run').disabled=true; $('status').classList.remove('error'); $('status').textContent='Loading published snapshots…';
    try {
      if (!publishedSnapshots) {
        const response=await fetch('site-data/strangle-snapshots.json');
        if (!response.ok) throw Error('Published snapshots are unavailable. Please contact the admin.');
        publishedSnapshots=await response.json();
      }
      const result=calculateSaved(getInputs(),publishedSnapshots);
      draw(result);
      $('status').textContent='Calculated from published snapshots. For missing data, ask the admin to fetch it locally and update the report.';
    } catch(error) {
      $('entries').replaceChildren();
      for(const id of ['calculated','pending','net']) $(id).textContent='—';
      $('status').textContent=error.message; $('status').classList.add('error');
    } finally { $('run').disabled=false; }
  }
  $('settings').addEventListener('submit',event=>{event.preventDefault();run()});
  run();
}

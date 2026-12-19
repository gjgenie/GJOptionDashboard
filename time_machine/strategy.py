"""Experimental translation of GJ Index Time Machine V3/V4 core logic for 5-minute NIFTY bars.

TradingView execution parity has not been established. Entries and close orders
are modelled at the signal bar close, as process_orders_on_close is enabled.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from collections import defaultdict
from decimal import Decimal
import csv

@dataclass(frozen=True)
class Bar:
    start: datetime
    open: float
    high: float
    low: float
    close: float


def load_5m(path):
    buckets=defaultdict(list)
    with open(path,newline='') as f:
        for r in csv.DictReader(f):
            dt=datetime.fromisoformat(r['Timestamp'])
            bucket=dt.replace(minute=dt.minute//5*5,second=0,microsecond=0)
            buckets[bucket].append((dt,r))
    bars=[]
    for dt, group in sorted(buckets.items()):
        group.sort(key=lambda x:x[0])
        # Incomplete candles are not silently synthesized.
        if [x[0] for x in group] != [dt+timedelta(minutes=i) for i in range(5)]:
            raise ValueError(f'Incomplete 5-minute candle at {dt}')
        rs=[r for _,r in group]
        bars.append(Bar(dt,float(rs[0]['Open']),max(float(r['High']) for r in rs),min(float(r['Low']) for r in rs),float(rs[-1]['Close'])))
    return bars


def tradingview_comparison_bars(bars):
    """Exclude suspect late bars from the 2026 comparison dataset.

    On ordinary weekdays the source frequently repeats one price across both
    15:15 and 15:20, followed by a possibly adjusted close at 15:25. Excluding
    this pattern matches the supplied 4 and 25 November TradingView charts.
    This is an inferred data adjustment, not a verified exchange calendar;
    the raw source and special weekend sessions remain untouched.
    """
    daily=defaultdict(dict)
    for bar in bars:
        if bar.start.year==2026 and bar.start.weekday()<5 and bar.start.hour==15:
            daily[bar.start.date()][bar.start.minute]=bar
    adjusted=set()
    for day, group in daily.items():
        a,b=group.get(15),group.get(20)
        if a and b and b.open==b.high==b.low==b.close==a.close and a.high-a.low<=0.00001*abs(a.close):
            adjusted.add(day)
    return [bar for bar in bars if not (bar.start.date() in adjusted and bar.start.hour==15 and bar.start.minute in (15,20,25))]


def fixed_target_fill(bar, direction, target):
    """Approximate a profit-limit fill using OHLC; the precise fill minute is unknown."""
    if direction == 'BUY' and bar.high >= target:
        return max(target, bar.open)
    if direction == 'SELL' and bar.low <= target:
        return min(target, bar.open)
    return None


def operator_states(bars):
    """RSI divergence state available to each bar before its close updates it."""
    n=len(bars); rsis=[None]*n; gains=[]; losses=[]; avg_gain=avg_loss=None
    for i in range(1,n):
        change=bars[i].close-bars[i-1].close
        gain=max(change,0);loss=max(-change,0)
        if avg_gain is None:
            gains.append(gain);losses.append(loss)
            if len(gains)<14: continue
            avg_gain=sum(gains)/14;avg_loss=sum(losses)/14
        else:
            avg_gain=(avg_gain*13+gain)/14;avg_loss=(avg_loss*13+loss)/14
        rsis[i]=100 if avg_loss==0 and avg_gain>0 else 0 if avg_gain==0 and avg_loss>0 else 50 if avg_loss==avg_gain==0 else 100-100/(1+avg_gain/avg_loss)
    result=[];state='Neutral';last_low=last_high=None
    for i in range(n):
        result.append(state)  # Pine updates divStatus after entry checks on the bar.
        j=i-5
        if j<5 or any(v is None for v in rsis[j-5:i+1]): continue
        v=rsis[j]; left=rsis[j-5:j]; right=rsis[j+1:i+1]
        low=all(v<=x for x in left) and all(v<x for x in right)
        high=all(v>=x for x in left) and all(v>x for x in right)
        if low:
            if last_low and 5<=i-last_low[0]-1<=60 and v>last_low[1] and bars[j].low<last_low[2]:state='Buy on Dip'
            last_low=(i,v,bars[j].low)
        if high:
            if last_high and 5<=i-last_high[0]-1<=60 and v<last_high[1] and bars[j].high>last_high[2]:state='Sell on Rise'
            last_high=(i,v,bars[j].high)
    return result


def run(bars, buffer_pct=0.01, risk_reward=6.0, trail=True, operator=False, pnl_exit=None, risk_control=None, entry_filter=None):
    """Return index trades and cycle reference bars. Times are IST naive.

    Implements NIFTY's 33-bar cycle, monthly window anchor, breakout/retrace,
    12-bar swing, close-confirmed stops, trailing, cycle and 14:55 close exits.
    Fixed targets use a five-minute OHLC limit-fill approximation; option exit
    timing for intrabar targets is the candle close proxy. This is a prototype.
    """
    if buffer_pct < 0 or risk_reward <= 0:
        raise ValueError('Entry buffer must be nonnegative and reward must be positive')
    trades=[]; refs=[]; pos=None; anchor=None; month=None
    operator_by_bar=operator_states(bars) if operator else None
    window=False; day_high=day_low=None; hi_start=lo_start=None; hi_checked=lo_checked=False
    intraday_high=intraday_low=None; open_idx=None
    captured=False; allow=True; buy_done=sell_done=False; locked=False
    buy_break=sell_break=False; buy_retrace=sell_retrace=False
    buy_high=sell_low=buy_retrace_high=sell_retrace_low=None
    buy_bar=sell_bar=None; ref_high=ref_low=None; ref_time=None
    prev_day=None
    def close_trade(bar,reason,fill=None,event=None):
        nonlocal pos
        pos.update(exit_candle=bar.start,exit_time=bar.start+timedelta(minutes=5),index_exit=bar.close if fill is None else fill,exit_bar_close=bar.close,exit_reason=reason,exit_time_quality='5m bar-close proxy for intrabar target' if reason=='TP' else 'bar close')
        if event: pos.update(event)
        if risk_control: risk_control.trade_closed(pos)
        trades.append(pos);pos=None
    for i,b in enumerate(bars):
        if month != (b.start.year,b.start.month):
            month=(b.start.year,b.start.month);window=False
            day_high=day_low=None;hi_start=lo_start=None;hi_checked=lo_checked=False
        hm=b.start.hour*60+b.start.minute
        at_open=hm==555
        if at_open:
            open_idx=i;intraday_high=b.high;intraday_low=b.low
        if open_idx is not None:
            intraday_high=max(intraday_high,b.high);intraday_low=min(intraday_low,b.low)
        signal_session=555<=hm<920
        exit_bar=hm+5==895
        cycle=(anchor is not None and i>anchor and (i-anchor)%33==0 and prev_day==b.start.date() and hm<895 and signal_session)
        ref=(anchor is not None and i>anchor and (i-anchor)%33==0 and prev_day==b.start.date() and hm<=895 and signal_session)
        if ref:
            ref_high,ref_low=b.high,b.low;ref_time=b.start;captured=True;allow=True;buy_done=sell_done=False
            buy_break=sell_break=buy_retrace=sell_retrace=False
            buy_high=sell_low=buy_retrace_high=sell_retrace_low=None;buy_bar=sell_bar=None
            refs.append({'time':b.start.isoformat(),'high':b.high,'low':b.low})
        bars_in=0 if open_idx is None else i-open_idx
        low_swing=intraday_low if open_idx is None or bars_in<12 else min(x.low for x in bars[i-11:i+1])
        high_swing=intraday_high if open_idx is None or bars_in<12 else max(x.high for x in bars[i-11:i+1])
        if not locked and captured and allow and pos is None and not cycle and signal_session:
            if not buy_done and not buy_break and b.close>ref_high:
                buy_break=True;buy_retrace=False;buy_bar=i;buy_high=b.high;buy_retrace_high=None
            if not sell_done and not sell_break and b.close<ref_low:
                sell_break=True;sell_retrace=False;sell_bar=i;sell_low=b.low;sell_retrace_low=None
        if buy_break and not buy_retrace and not buy_done and buy_bar is not None and signal_session and i>buy_bar and b.low<=ref_high:
            buy_retrace=True;buy_retrace_high=b.high
        if sell_break and not sell_retrace and not sell_done and sell_bar is not None and signal_session and i>sell_bar and b.high>=ref_low:
            sell_retrace=True;sell_retrace_low=b.low
        buy_direct=captured and allow and not buy_done and buy_break and buy_high is not None and b.high>buy_high*(1+buffer_pct/100) and pos is None and not cycle
        buy_ret=captured and allow and not buy_done and buy_retrace and buy_retrace_high is not None and buy_bar is not None and i>buy_bar and b.high>buy_retrace_high*(1+buffer_pct/100) and pos is None and not cycle
        sell_direct=captured and allow and not sell_done and sell_break and sell_low is not None and b.low<sell_low*(1-buffer_pct/100) and pos is None and not cycle
        sell_ret=captured and allow and not sell_done and sell_retrace and sell_retrace_low is not None and sell_bar is not None and i>sell_bar and b.low<sell_retrace_low*(1-buffer_pct/100) and pos is None and not cycle
        # The original submits market orders on the confirmed bar, not stop orders.
        new_entry=False
        if not locked and not cycle and not exit_bar and signal_session and pos is None and (risk_control is None or risk_control.can_enter(b.start.date())):
            if (buy_direct or buy_ret) and (not operator or operator_by_bar[i]=='Buy on Dip') and (entry_filter is None or entry_filter('BUY',b)):
                trigger=(buy_high if buy_direct else buy_retrace_high)*(1+buffer_pct/100)
                stop=min(low_swing,ref_low); risk=trigger-stop
                if risk>0:
                    pos={'direction':'BUY','reference_candle':ref_time,'signal_candle':bars[buy_bar].start,'entry_candle':b.start,'entry_time':b.start+timedelta(minutes=5),'index_entry':b.close,'trigger_level':trigger,'stop':stop,'initial_stop':stop,'risk':risk,'target':trigger+risk_reward*risk,'t_hits':[False]*5}
                    new_entry=True;buy_break=buy_retrace=sell_break=sell_retrace=False
            elif (sell_direct or sell_ret) and (not operator or operator_by_bar[i]=='Sell on Rise') and (entry_filter is None or entry_filter('SELL',b)):
                trigger=(sell_low if sell_direct else sell_retrace_low)*(1-buffer_pct/100)
                stop=max(high_swing,ref_high);risk=stop-trigger
                if risk>0:
                    pos={'direction':'SELL','reference_candle':ref_time,'signal_candle':bars[sell_bar].start,'entry_candle':b.start,'entry_time':b.start+timedelta(minutes=5),'index_entry':b.close,'trigger_level':trigger,'stop':stop,'initial_stop':stop,'risk':risk,'target':trigger-risk_reward*risk,'t_hits':[False]*5}
                    new_entry=True;buy_break=buy_retrace=sell_break=sell_retrace=False
        if pos and not new_entry:
            direction=pos['direction']
            sign=1 if direction=='BUY' else -1
            # Scan snapshots strictly before this bar closes; an index exit at
            # the same close takes precedence. Scan the close below if needed.
            if pnl_exit:
                event=pnl_exit(pos,b,False)
                if event:
                    close_trade(b,'P&L TSL',event=event)
            fill = fixed_target_fill(b, direction, pos['target']) if pos and not trail else None
            if fill is not None:
                if direction=='BUY': buy_done=True
                else: sell_done=True
                close_trade(b,'TP',fill)
            elif pos:
                if trail:
                    for level in range(1,6):
                        tgt=pos['trigger_level']+sign*level*pos['risk']
                        if (b.high>=tgt if sign==1 else b.low<=tgt): pos['t_hits'][level-1]=True
                    for level,hit in enumerate(pos['t_hits'],1):
                        if hit:
                            trail_level=pos['trigger_level']+sign*(level-1)*pos['risk']
                            pos['stop']=max(pos['stop'],trail_level) if sign==1 else min(pos['stop'],trail_level)
                if not ref and (b.close<=pos['stop'] if sign==1 else b.close>=pos['stop']):
                    reason='Trail SL' if trail and pos['stop']!=pos['initial_stop'] else 'SL'
                    if reason=='Trail SL':locked=True
                    close_trade(b,reason)
        if exit_bar:
            if pos:close_trade(b,'Universal Time Exit')
            allow=False;captured=False
        if cycle and not exit_bar:
            locked=False
            if pos:close_trade(b,'Cycle Reset')
        if ref and risk_control:
            risk_control.cycle_started(b.start.date(),ref_time)
        if pos and not new_entry and pnl_exit:
            event=pnl_exit(pos,b,True)
            if event:
                close_trade(b,'P&L TSL',event=event)
        # The monthly window updates the array after the cycle logic in Pine.
        if at_open and not window:
            day_high=b.high;day_low=b.low;hi_start=lo_start=i;hi_checked=lo_checked=False
        if not window and day_high is not None and not at_open:
            if b.high>day_high:day_high=b.high;hi_start=i;hi_checked=False
            if b.low<day_low:day_low=b.low;lo_start=i;lo_checked=False
        if not window and hi_start is not None and not hi_checked and i==hi_start+33:
            hi_checked=True
            if b.low<=day_low: day_low=b.low;window=True;anchor=i
        if not window and lo_start is not None and not lo_checked and i==lo_start+33:
            lo_checked=True
            if b.high>=day_high: day_high=b.high;window=True;anchor=i
        prev_day=b.start.date()
    return trades,refs

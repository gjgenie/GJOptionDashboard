"""Five-minute Pine-style breakout simulation; intrabar fills use the OHLC path."""
import csv
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, time
from decimal import Decimal, ROUND_HALF_UP

@dataclass(frozen=True)
class Bar:
    start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def load_bars(paths):
    groups=defaultdict(list)
    for path in paths:
        with open(path,newline='') as f:
            for row in csv.DictReader(f):
                dt=datetime.fromisoformat(row['Timestamp'])
                key=dt.replace(minute=dt.minute//5*5,second=0,microsecond=0)
                groups[key].append((dt,row))
    bars=[]
    for at,group in sorted(groups.items()):
        group.sort(key=lambda x:x[0])
        if [t for t,_ in group] != [at+timedelta(minutes=i) for i in range(5)]:
            raise ValueError(f'Incomplete five-minute candle at {at}')
        rows=[row for _,row in group]
        bars.append(Bar(at,float(rows[0]['Open']),max(float(x['High']) for x in rows),min(float(x['Low']) for x in rows),float(rows[-1]['Close']),sum(float(x.get('Volume') or 0) for x in rows)))
    return bars


def tick(value):
    return float((Decimal(str(value))/Decimal('0.05')).quantize(Decimal('1'),rounding=ROUND_HALF_UP)*Decimal('0.05'))


def run(bars, max_trades=20, buffer=2, stop=20, target=40):
    mid=deque(maxlen=34); volumes=deque(maxlen=20); flows=deque(maxlen=20)
    prev_ao=prev_cmf=None; pending={}; position=None; trades=[]; day=None; count=0
    stop=tick(stop); target=tick(target)
    for bar in bars:
        close_at=bar.start+timedelta(minutes=5)
        if close_at.date()!=day:
            day=close_at.date(); count=0; pending.clear()
        exited=False
        # TradingView's documented broker-emulator assumption chooses the closest extreme first.
        path=[bar.open,bar.high,bar.low,bar.close] if abs(bar.open-bar.high)<abs(bar.open-bar.low) else [bar.open,bar.low,bar.high,bar.close]
        def enter(direction, price, signal):
            nonlocal position,count
            position={'direction':direction,'entry_candle':bar.start,'entry_time':close_at,'signal_candle':signal,'reference_candle':signal,'index_entry':price,'trigger_level':price,'stop':tick(price-stop if direction=='BUY' else price+stop),'target':tick(price+target if direction=='BUY' else price-target)}
            count+=1; pending.clear()
        def leave(price,reason):
            nonlocal position,exited
            position.update(exit_candle=bar.start,exit_time=close_at,index_exit=price,exit_bar_close=bar.close,exit_reason=reason,exit_time_quality='5m bar-close snapshot proxy for intrabar fill')
            trades.append(position);position=None;exited=True
        # Gap through a pending order or an attached exit fills at the open.
        if position:
            p=position
            if (p['direction']=='BUY' and bar.open<=p['stop']) or (p['direction']=='SELL' and bar.open>=p['stop']): leave(bar.open,'SL')
            elif (p['direction']=='BUY' and bar.open>=p['target']) or (p['direction']=='SELL' and bar.open<=p['target']): leave(bar.open,'TP')
        elif pending:
            for side in ('BUY','SELL'):
                if side in pending and ((side=='BUY' and bar.open>=pending[side][0]) or (side=='SELL' and bar.open<=pending[side][0])):
                    enter(side,bar.open,pending[side][1]);break
        for a,b in zip(path,path[1:]):
            if exited: break
            if position:
                p=position; candidates=[]
                for label,level in [('SL',p['stop']),('TP',p['target'])]:
                    if min(a,b)<=level<=max(a,b):candidates.append((abs(level-a),label,level))
                if candidates:
                    _,reason,price=min(candidates);leave(price,reason)
            elif pending:
                candidates=[]
                for side,(level,signal) in pending.items():
                    if (side=='BUY' and a<=level<=b) or (side=='SELL' and b<=level<=a):candidates.append((abs(level-a),side,level,signal))
                if candidates:
                    _,side,level,signal=min(candidates);enter(side,level,signal)
                    p=position; candidates=[]
                    for label,level2 in [('SL',p['stop']),('TP',p['target'])]:
                        if min(level,b)<=level2<=max(level,b):candidates.append((abs(level2-level),label,level2))
                    if candidates:
                        _,reason,price=min(candidates);leave(price,reason)
        mid.append((bar.high+bar.low)/2)
        mult=((bar.close-bar.low)-(bar.high-bar.close))/(bar.high-bar.low) if bar.high!=bar.low else 0
        volumes.append(bar.volume);flows.append(mult*bar.volume)
        ao=(sum(list(mid)[-5:])/5-sum(mid)/34) if len(mid)==34 else None
        cmf=(sum(flows)/sum(volumes)) if len(volumes)==20 and sum(volumes)>0 else None
        if close_at.time()>=time(15,10):
            pending.clear()
            if position:leave(bar.close,'15:10 exit')
        elif close_at.time()>=time(15,0):
            pending.clear()
        elif close_at.time()>=time(9,30) and count<max_trades and not position and not exited and ao is not None and prev_ao is not None and cmf is not None and prev_cmf is not None:
            if ao>0 and ao>prev_ao and cmf>0 and cmf>prev_cmf:
                price=tick(bar.high+buffer)
                if price>bar.close: pending['BUY']=(price,bar.start)
            if ao<0 and ao<prev_ao and cmf<0 and cmf<prev_cmf:
                price=tick(bar.low-buffer)
                if price<bar.close: pending['SELL']=(price,bar.start)
        prev_ao,prev_cmf=ao,cmf
    return trades

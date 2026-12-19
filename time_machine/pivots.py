"""Standard daily pivots from the previous complete source session."""
import csv
from collections import defaultdict
from datetime import datetime, time, timedelta


def daily_pivots(bars, calendar=None):
    sessions={}
    if calendar is not None:
        with open(calendar,newline='') as f:
            sessions={datetime.fromisoformat(r['date']).date():r for r in csv.DictReader(f)}
    grouped=defaultdict(list)
    for bar in bars:grouped[bar.start.date()].append(bar)
    days=sorted(grouped);result={}
    open_days=sorted(day for day,row in sessions.items() if row['status']=='OPEN')
    for i,day in enumerate(days):
        previous=days[i-1] if i else None
        if sessions and day>min(sessions):
            preceding=[d for d in open_days if d<day]
            previous=preceding[-1] if preceding else None
        source=sorted(grouped.get(previous,[]),key=lambda b:b.start)
        if not source:continue
        session=sessions.get(previous,{})
        opened=time.fromisoformat(session.get('open') or '09:15')
        closed=time.fromisoformat(session.get('close') or '15:30')
        # Older calendars record the option collection window, not market hours.
        if (opened,closed)==(time(9,16),time(15,16)):
            opened,closed=time(9,15),time(15,30)
        start=datetime.combine(previous,opened);end=datetime.combine(previous,closed)
        expected=[]
        while start<end:
            expected.append(start);start+=timedelta(minutes=5)
        if not expected or [b.start for b in source]!=expected:continue
        high=max(b.high for b in source);low=min(b.low for b in source);close=source[-1].close
        pivot=(high+low+close)/3
        result[day]={'pivot_source_date':str(previous),'pivot_p':pivot,
                     'pivot_r1':2*pivot-low,'pivot_s1':2*pivot-high}
    return result


def allows_entry(levels, direction, close):
    if levels is None:return False
    return close>levels['pivot_r1'] if direction=='BUY' else close<levels['pivot_s1']

from datetime import date, datetime, timedelta, time
from zoneinfo import ZoneInfo
import csv


def parse_date(value):
    return date.fromisoformat(str(value))


def sessions(start, end, config):
    """Calendar contains a row for every date covered: date,status,open,close.

    Status OPEN (including special sessions) or CLOSED is explicit; no guessed holidays.
    """
    with open(config['market']['calendar_file'], newline='') as f:
        rows = {r['date']: r for r in csv.DictReader(f)}
    day = start
    while day <= end:
        row = rows.get(day.isoformat())
        if row is None or row['status'] not in ('OPEN', 'CLOSED'):
            raise ValueError(f'Calendar missing verified status for {day}')
        if row['status'] == 'OPEN':
            yield day, row
        day += timedelta(days=1)


def minutes(day, session, config):
    market = config['market']
    tz = ZoneInfo(market['timezone'])
    start = datetime.combine(day, time.fromisoformat(session.get('open') or market['open_time']), tz)
    end = datetime.combine(day, time.fromisoformat(session.get('close') or market['close_time']), tz)
    step = int(config['historical']['interval_minutes'])
    if step <= 0 or end <= start:
        raise ValueError('Invalid session or interval')
    while start < end or (market['include_closing_snapshot'] and start == end):
        yield start
        start += timedelta(minutes=step)

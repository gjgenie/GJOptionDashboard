from datetime import date
from pathlib import Path
import sys
import yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from collect_november_2026 import plan


def test_november_schedule_and_expiries():
    config=yaml.safe_load(Path('config.yaml').read_text())
    config['market']['calendar_file']='calendar_november_2026.csv'
    data=list(plan(config))
    assert len(data)==7205
    assert not any(dt.day in (10,24) for dt,_ in data)
    special=[(dt,ex) for dt,ex in data if dt.date()==date(2026,11,8)]
    assert len(special)==80 and special[0][0].strftime('%H:%M')=='14:20' and special[-1][0].strftime('%H:%M')=='15:39'
    assert all(expiry==date(2026,11,9) for _,expiry in special)
    assert all(expiry>=dt.date() for dt,expiry in data)

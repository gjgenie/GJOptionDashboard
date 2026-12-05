import sys, tempfile, unittest, json
from pathlib import Path
from datetime import date, datetime
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timestamp_utils import minutes, sessions
from expiry_resolver import resolve
from csv_manager import extract, read, save, complete, write_atomic
from checkpoint_manager import update

class CoreTests(unittest.TestCase):
    def test_minutes(self):
        c={'market':{'timezone':'Asia/Kolkata','open_time':'09:15','close_time':'15:30','include_closing_snapshot':False},'historical':{'interval_minutes':1}}
        values=list(minutes(date(2026,11,20),{},c))
        self.assertEqual((len(values),values[-1].strftime('%H:%M')), (375,'15:29'))
        self.assertEqual(int(datetime(2026,11,20,10,tzinfo=ZoneInfo('Asia/Kolkata')).timestamp()),1795149000)
    def test_calendar_and_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'cal').write_text('date,status,open,close\n2026-11-20,OPEN,,\n2026-11-21,CLOSED,,\n')
            (p/'exp').write_text('listed_from,expiry,monthly\n2026-01-01,2026-11-23,true\n2026-01-01,2026-12-01,false\n')
            c={'market':{'calendar_file':str(p/'cal')},'expiry':{'mode':'NEAREST','allow_expiry_day':True,'contracts_file':str(p/'exp')}}
            self.assertEqual(len(list(sessions(date(2026,11,20),date(2026,11,21),c))),1)
            self.assertEqual(resolve(date(2026,11,20),c),date(2026,11,23))
            c['expiry']['mode']='NEXT'; self.assertEqual(resolve(date(2026,11,20),c),date(2026,12,1))
    def test_storage(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'day.csv'; dt=datetime(2026,11,20,10,tzinfo=ZoneInfo('Asia/Kolkata'))
            payload={'spotPrice':100,'extra':{'nested':[1]},'optionchaindata':[{'Strikes':100,'CallLTP':0,'PutLTP':'-'},{'Strikes':110,'extra':[1,2]}]}
            rows=extract(payload,dt,'NIFTY',date(2026,11,23))
            self.assertEqual((rows[0]['strike.CallLTP'],rows[0]['strike.PutLTP'],rows[0]['is_atm']),('0','-','True'))
            self.assertEqual(json.loads(rows[0]['meta.extra']),{'nested':[1]})
            self.assertTrue(save(p,rows)); self.assertFalse(save(p,rows)); self.assertTrue(complete(read(p)))
            write_atomic(p,rows[:1]); self.assertFalse(complete(read(p))); self.assertTrue(save(p,rows))
            later=extract({'optionchaindata':[{'Strikes':100,'new':'value'}]},dt.replace(minute=1),'NIFTY',date(2026,11,23))
            self.assertTrue(save(p,later)); self.assertEqual(read(p)[-1]['strike.new'],'value')
    def test_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'status'; update(p,'a',{'status':'complete'}); update(p,'b',{'status':'missing'})
            self.assertEqual(set(json.loads(p.read_text())),{'a','b'})
if __name__=='__main__': unittest.main()

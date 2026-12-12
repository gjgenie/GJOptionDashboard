"""Minute-by-minute option P&L stop using the entry contract only."""
import json
import os
import tempfile
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo
from csv_manager import extract
from opstra_client import StopCollection
from time_machine.prices import expiry_for, price_for, read_cache, save_cache, valid_price

TZ=ZoneInfo('Asia/Kolkata')

class PnlTrail:
    def __init__(self, atm, calendar, cache_path, position, activation, profit_step, trail_step, start, end, client=None):
        self.atm=atm; self.calendar=calendar; self.cache_path=Path(cache_path); self.position=position
        self.activation=activation; self.profit_step=profit_step; self.trail_step=trail_step; self.start=start; self.end=end; self.client=client
        self.cache=read_cache(self.cache_path); self.chains={}; self.requests=0; self.warning=''
        self.enabled=True;self.risk_control=None

    def chain(self, dt, expiry):
        stamp=int(dt.timestamp()); key=(stamp,expiry)
        if key in self.chains: return self.chains[key]
        path=self.cache_path.parent/'time_machine_chains'/f'NIFTY_{stamp}_{expiry}.json'
        payload=None
        if path.exists():
            try:
                payload=json.loads(path.read_text()); extract(payload,dt,'NIFTY',expiry,'ALL')
            except (OSError,ValueError,TypeError,KeyError): payload=None
        if payload is None and self.client:
            try:
                self.requests+=1; payload=self.client.fetch(dt,'NIFTY',expiry)
            except StopCollection as exc:
                self.warning=f'Opstra retrieval stopped: {exc}'; self.client=None; payload=None
            try:
                extract(payload,dt,'NIFTY',expiry,'ALL')
            except (ValueError,TypeError,KeyError): payload=None
            if payload is not None:
                path.parent.mkdir(parents=True,exist_ok=True)
                fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.chain-')
                try:
                    with os.fdopen(fd,'w') as f: json.dump(payload,f,allow_nan=False); f.flush(); os.fsync(f.fileno())
                    os.replace(tmp,path)
                finally:
                    if os.path.exists(tmp): os.unlink(tmp)
        self.chains[key]=payload
        return payload

    def quote(self, dt, expiry, strike, opt):
        stamp=int(dt.timestamp()); row=self.atm.get(stamp)
        if row and row.get('expiry')==expiry.isoformat():
            try:
                if Decimal(row['strike.Strikes'])==strike:
                    p=price_for(row,opt)
                    if p is not None:return p
            except (InvalidOperation,KeyError): pass
        key=(str(stamp),expiry.isoformat(),strike,opt)
        if key in self.cache:
            p=valid_price(self.cache[key]['price'])
            if p is not None:return p
        payload=self.chain(dt,expiry)
        if isinstance(payload,dict):
            for item in payload.get('optionchaindata',[]):
                try: match=Decimal(str(item.get('Strikes')))==strike
                except (InvalidOperation,AttributeError): match=False
                if match:
                    p=valid_price(item.get('CallLTP' if opt=='CE' else 'PutLTP'))
                    if p is not None:
                        self.cache[key]={'requested_timestamp':str(stamp),'expiry':expiry.isoformat(),'strike':str(strike),'option_type':opt,'price':str(p),'provenance':'opstra snapshot'}
                        save_cache(self.cache_path,self.cache)
                        return p
        return None

    def initialize(self,pos):
        from datetime import date
        dt=pos['entry_time'].replace(tzinfo=TZ); exp=expiry_for(dt.date(),self.calendar)
        if not exp: return 'Expiry unavailable'
        expiry=date.fromisoformat(exp); row=self.atm.get(int(dt.timestamp()))
        if not row or row.get('expiry')!=exp:
            payload=self.chain(dt,expiry)
            try: row=extract(payload,dt,'NIFTY',expiry,'ATM')[0]
            except (ValueError,TypeError,KeyError,IndexError):return 'Entry snapshot unavailable'
        try:
            strike=Decimal(row['strike.Strikes']); lot=Decimal(str(row['meta.lotsize']))
            if not strike.is_finite() or not lot.is_finite() or lot<=0 or lot!=int(lot):raise ValueError()
        except (InvalidOperation,ValueError,KeyError,TypeError):return 'Entry strike or lot size unavailable'
        opt=('CE' if pos['direction']=='BUY' else 'PE') if self.position=='buy' else ('PE' if pos['direction']=='BUY' else 'CE')
        premium=price_for(row,opt)
        if premium is None:return 'Entry premium unavailable'
        pos['_pnl']={'expiry':expiry,'strike':strike,'lot':lot,'opt':opt,'entry':premium,'stop':None}
        return None

    def __call__(self,pos,bar,at_close):
        if not self.start<=pos['entry_time'].date()<=self.end:return None
        risk_active=self.risk_control is not None and self.risk_control.should_monitor(pos)
        if not self.enabled and not risk_active:return None
        if pos.get('_pnl_error') or (risk_active and pos.get('_risk_error')):return None
        if '_pnl' not in pos:
            error=self.initialize(pos)
            if error:
                if self.enabled:pos['_pnl_error']=error
                if risk_active:self.risk_control.missing(pos,error)
                return None
        state=pos['_pnl']; close=bar.start+timedelta(minutes=5)
        times=[close] if at_close else [bar.start+timedelta(minutes=n) for n in range(1,5)]
        for moment in times:
            if moment<=pos['entry_time']:continue
            dt=moment.replace(tzinfo=TZ); value=self.quote(dt,state['expiry'],state['strike'],state['opt'])
            if value is None:
                message=f'Missing original-contract snapshot at {moment:%H:%M}'
                if self.enabled:pos['_pnl_error']=message
                if risk_active:self.risk_control.missing(pos,message)
                return None
            pnl=(value-state['entry'] if self.position=='buy' else state['entry']-value)*state['lot']
            if risk_active:
                event=self.risk_control.observe(pos,moment,pnl)
                if event:return event
            if not self.enabled:continue
            if pnl>=self.activation:
                locked=((pnl-self.activation)//self.profit_step)*self.trail_step
                state['stop']=max(state['stop'],locked) if state['stop'] is not None else locked
            if state['stop'] is not None and pnl<=state['stop']:
                return {'exit_time':moment,'exit_candle':moment,'exit_reason':'P&L TSL','exit_time_quality':'one-minute option snapshot','index_exit':None,'exit_bar_close':None,'pnl_locked':str(state['stop'])}
        return None

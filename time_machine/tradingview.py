"""Read TradingView's exported trade list as ground-truth trades, not signals."""
import csv
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation


def load_tradingview(path):
    trades={}
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        required={'Trade number','Type','Date and time','Signal','Price'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('TradingView CSV is missing required trade columns')
        for row in reader:
            number=row['Trade number'].strip(); kind=row['Type'].strip().lower()
            if kind not in ('entry long','entry short','exit long','exit short'): raise ValueError(f'Unsupported trade type: {kind}')
            side='entry' if kind.startswith('entry ') else 'exit'
            pair=trades.setdefault(number,{})
            if side in pair:raise ValueError(f'Duplicate {side} for trade {number}')
            try:
                price=Decimal(row['Price'].replace(',','').strip())
                at=datetime.fromisoformat(row['Date and time'].strip())
                if not price.is_finite() or price<=0 or at.tzinfo is not None:raise ValueError()
            except (InvalidOperation,ValueError):raise ValueError(f'Invalid price or time in trade {number}')
            pair[side]={'direction':'BUY' if kind.endswith('long') else 'SELL','time':at,'price':float(price),'signal':row['Signal'].strip()}
    result=[]
    for number,pair in trades.items():
        if set(pair)!={'entry','exit'}:raise ValueError(f'Incomplete TradingView trade {number}')
        a,z=pair['entry'],pair['exit']
        if a['direction']!=z['direction'] or z['time']<a['time']:raise ValueError(f'Invalid entry/exit for trade {number}')
        result.append({'tv_trade_number':number,'direction':a['direction'],'entry_candle':a['time'],
                       'entry_time':a['time']+timedelta(minutes=5),'index_entry':a['price'],
                       'exit_candle':z['time'],'exit_time':z['time']+timedelta(minutes=5),
                       'index_exit':z['price'],'exit_bar_close':z['price'],'exit_reason':z['signal'],
                       'exit_time_quality':'bar-close snapshot; intrabar fill timing is not verified',
                       'reference_candle':'','signal_candle':''})
    return sorted(result,key=lambda x:(x['entry_time'],x['tv_trade_number']))

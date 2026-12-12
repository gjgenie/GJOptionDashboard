"""Optional one-lot risk budget for the cycle following the first winning trade."""
from decimal import Decimal
from zoneinfo import ZoneInfo


class CycleRisk:
    def __init__(self, fraction=Decimal('0.5')):
        self.fraction = Decimal(str(fraction))
        if not self.fraction.is_finite() or not Decimal('0') < self.fraction <= Decimal('1'):
            raise ValueError('Risk fraction must be greater than zero and at most one')
        self.day = None
        self._reset()

    def _reset(self):
        self.first_cycle = None
        self.first_closed = False
        self.budget = None
        self.next_cycle = None
        self.next_pnl = Decimal('0')
        self.stopped = False
        self.unverified = False

    def _day(self, day):
        if self.day != day:
            self.day = day
            self._reset()

    def _in_next_cycle(self, reference):
        if self.budget is None or reference is None or reference == self.first_cycle:
            return False
        if self.next_cycle is None:
            self.next_cycle = reference
        return reference == self.next_cycle

    def can_enter(self, day):
        self._day(day)
        return not self.stopped

    def cycle_started(self, day, reference):
        self._day(day)
        if self.budget is not None and self.next_cycle is None and reference != self.first_cycle:
            self.next_cycle = reference

    def observe(self, day, reference, open_pnl):
        """Return True when the next cycle's cumulative one-lot loss hits its budget."""
        self._day(day)
        if not self._in_next_cycle(reference):
            return False
        if open_pnl is None:
            self.unverified = True
            return False
        if self.next_pnl + Decimal(str(open_pnl)) <= -self.budget:
            self.stopped = True
            return True
        return False

    def closed(self, day, reference, pnl):
        self._day(day)
        if not self.first_closed:
            self.first_closed = True
            self.first_cycle = reference
            if pnl is None:
                self.unverified = True
            elif Decimal(str(pnl)) > 0:
                self.budget = Decimal(str(pnl)) * self.fraction
            return
        if self._in_next_cycle(reference):
            if pnl is None:
                self.unverified = True
                return
            self.next_pnl += Decimal(str(pnl))
            if self.next_pnl <= -self.budget:
                self.stopped = True


class CycleRiskMonitor:
    """Connect the cycle budget to the existing original-contract quote cache."""
    def __init__(self, tracker, start, end, fraction=Decimal('0.5')):
        self.tracker = tracker
        self.start, self.end = start, end
        self.risk = CycleRisk(fraction)
        self.uncertain_days = set()

    def can_enter(self, day):
        return self.risk.can_enter(day)

    def cycle_started(self, day, reference):
        if self.start <= day <= self.end:
            self.risk.cycle_started(day, reference)

    def should_monitor(self, pos):
        day = pos['entry_time'].date()
        if not self.start <= day <= self.end:
            return False
        self.risk._day(day)
        return self.risk._in_next_cycle(pos.get('reference_candle'))

    def missing(self, pos, message):
        pos['_risk_error'] = message
        self.uncertain_days.add(pos['entry_time'].date().isoformat())
        self.risk.unverified = True

    def observe(self, pos, moment, pnl):
        if self.risk.observe(pos['entry_time'].date(), pos.get('reference_candle'), pnl):
            return {'exit_time': moment, 'exit_candle': moment, 'exit_reason': 'Risk management',
                    'exit_time_quality': 'one-minute option snapshot', 'index_exit': None,
                    'exit_bar_close': None, 'risk_limit': str(self.risk.budget)}
        return None

    def trade_closed(self, pos):
        day = pos['entry_time'].date()
        if not self.start <= day <= self.end:
            return
        if '_pnl' not in pos:
            error = self.tracker.initialize(pos)
            if error:
                self.missing(pos, error)
                self.risk.closed(day, pos.get('reference_candle'), None)
                return
        state = pos['_pnl']
        moment = pos['exit_time'].replace(tzinfo=ZoneInfo('Asia/Kolkata'))
        price = self.tracker.quote(moment, state['expiry'], state['strike'], state['opt'])
        if price is None:
            self.missing(pos, f'Missing original-contract exit snapshot at {moment:%H:%M}')
            self.risk.closed(day, pos.get('reference_candle'), None)
            return
        pnl = (price-state['entry'] if self.tracker.position=='buy' else state['entry']-price)*state['lot']
        self.risk.closed(day, pos.get('reference_candle'), pnl)

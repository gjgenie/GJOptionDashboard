from datetime import date, datetime
from decimal import Decimal

import pytest
from time_machine.cycle_risk import CycleRisk


DAY = date(2026, 1, 2)
FIRST = datetime(2026, 1, 2, 11)
NEXT = datetime(2026, 1, 2, 14)


def test_first_profit_limits_combined_next_cycle_loss_and_stops_day():
    risk = CycleRisk()
    risk.closed(DAY, FIRST, 3000)
    assert risk.budget == 1500
    assert not risk.observe(DAY, NEXT, -1000)
    risk.closed(DAY, NEXT, -1000)
    assert not risk.observe(DAY, NEXT, -499)
    assert risk.observe(DAY, NEXT, -500)
    assert not risk.can_enter(DAY)
    assert risk.can_enter(date(2026, 1, 3))


@pytest.mark.parametrize('first', [-500, 0])
def test_first_nonprofit_keeps_later_trading_normal(first):
    risk = CycleRisk()
    risk.closed(DAY, FIRST, first)
    assert not risk.observe(DAY, NEXT, -5000)
    assert risk.can_enter(DAY)


def test_profit_budget_applies_to_next_cycle_only():
    risk = CycleRisk()
    risk.closed(DAY, FIRST, 4000)
    assert risk.budget == 2000
    assert not risk.observe(DAY, FIRST, -5000)
    assert not risk.observe(DAY, NEXT, -100)
    assert not risk.observe(DAY, datetime(2026, 1, 2, 15), -5000)
    assert risk.can_enter(DAY)


def test_empty_next_cycle_does_not_move_limit_to_later_cycle():
    risk = CycleRisk()
    risk.closed(DAY, FIRST, 3000)
    risk.cycle_started(DAY, NEXT)
    assert not risk.observe(DAY, datetime(2026, 1, 2, 15), -5000)
    assert risk.can_enter(DAY)


def test_regular_exit_reaching_budget_also_stops_the_day():
    risk = CycleRisk()
    risk.closed(DAY, FIRST, 3000)
    risk.closed(DAY, NEXT, -1600)
    assert not risk.can_enter(DAY)


def test_next_cycle_gains_offset_its_later_losses():
    risk = CycleRisk()
    risk.closed(DAY, FIRST, 3000)
    risk.closed(DAY, NEXT, 500)
    assert not risk.observe(DAY, NEXT, -1999)
    assert risk.observe(DAY, NEXT, -2000)


def test_missing_price_marks_rule_unverified():
    risk = CycleRisk()
    risk.closed(DAY, FIRST, None)
    assert risk.unverified
    risk = CycleRisk()
    risk.closed(DAY, FIRST, 3000)
    assert not risk.observe(DAY, NEXT, None)
    assert risk.unverified


def test_custom_fraction_is_validated():
    risk = CycleRisk(Decimal('0.25'))
    risk.closed(DAY, FIRST, 4000)
    assert risk.budget == 1000
    with pytest.raises(ValueError):
        CycleRisk(0)


def test_monitor_uses_original_contract_one_lot_and_triggers_intrabar(tmp_path):
    from datetime import timedelta
    from types import SimpleNamespace
    from time_machine.cycle_risk import CycleRiskMonitor
    from time_machine.pnl_trail import PnlTrail

    tracker = PnlTrail({}, tmp_path/'calendar.csv', tmp_path/'quotes.csv', 'buy',
                       Decimal(1000), Decimal(500), Decimal(500), DAY, DAY)
    tracker.enabled = False
    tracker.initialize = lambda pos: pos.update(_pnl={'expiry': DAY, 'strike': Decimal(100),
                                                       'lot': Decimal(50), 'opt': 'CE',
                                                       'entry': Decimal(100)})
    prices = iter([Decimal(160), Decimal(80), Decimal(90)])
    tracker.quote = lambda moment, expiry, strike, opt: next(prices)
    monitor = CycleRiskMonitor(tracker, DAY, DAY)
    tracker.risk_control = monitor
    monitor.trade_closed({'entry_time': FIRST, 'exit_time': FIRST+timedelta(minutes=5),
                          'reference_candle': FIRST})
    assert monitor.risk.budget == 3000 * Decimal('0.5')
    monitor.trade_closed({'entry_time': NEXT, 'exit_time': NEXT+timedelta(minutes=5),
                          'reference_candle': NEXT})
    assert monitor.risk.next_pnl == -1000
    pos = {'entry_time': NEXT, 'reference_candle': NEXT}
    event = tracker(pos, SimpleNamespace(start=NEXT), False)
    assert event['exit_reason'] == 'Risk management'
    assert event['exit_time'] == NEXT+timedelta(minutes=1)
    assert not monitor.can_enter(DAY)


def test_missing_intrabar_quote_marks_day_unverified(tmp_path):
    from datetime import timedelta
    from types import SimpleNamespace
    from time_machine.cycle_risk import CycleRiskMonitor
    from time_machine.pnl_trail import PnlTrail

    tracker = PnlTrail({}, tmp_path/'calendar.csv', tmp_path/'quotes.csv', 'buy',
                       Decimal(1000), Decimal(500), Decimal(500), DAY, DAY)
    tracker.enabled = False
    tracker.initialize = lambda pos: pos.update(_pnl={'expiry': DAY, 'strike': Decimal(100),
                                                       'lot': Decimal(50), 'opt': 'CE',
                                                       'entry': Decimal(100)})
    prices = iter([Decimal(160), None])
    tracker.quote = lambda moment, expiry, strike, opt: next(prices)
    monitor = CycleRiskMonitor(tracker, DAY, DAY)
    tracker.risk_control = monitor
    monitor.trade_closed({'entry_time': FIRST, 'exit_time': FIRST+timedelta(minutes=5),
                          'reference_candle': FIRST})
    pos = {'entry_time': NEXT, 'reference_candle': NEXT}
    assert tracker(pos, SimpleNamespace(start=NEXT), False) is None
    assert DAY.isoformat() in monitor.uncertain_days
    assert 'Missing original-contract snapshot' in pos['_risk_error']


def test_trailing_and_risk_use_earliest_minute(tmp_path):
    from datetime import timedelta
    from types import SimpleNamespace
    from time_machine.cycle_risk import CycleRiskMonitor
    from time_machine.pnl_trail import PnlTrail

    tracker = PnlTrail({}, tmp_path/'calendar.csv', tmp_path/'quotes.csv', 'buy',
                       Decimal(1000), Decimal(500), Decimal(500), DAY, DAY)
    tracker.initialize = lambda pos: pos.update(_pnl={'expiry': DAY, 'strike': Decimal(100),
                                                       'lot': Decimal(50), 'opt': 'CE',
                                                       'entry': Decimal(100), 'stop': None})
    prices = iter([Decimal(160), Decimal(130), Decimal(80)])
    tracker.quote = lambda moment, expiry, strike, opt: next(prices)
    monitor = CycleRiskMonitor(tracker, DAY, DAY)
    tracker.risk_control = monitor
    monitor.trade_closed({'entry_time': FIRST, 'exit_time': FIRST+timedelta(minutes=5),
                          'reference_candle': FIRST})
    pos = {'entry_time': NEXT, 'reference_candle': NEXT}
    event = tracker(pos, SimpleNamespace(start=NEXT), False)
    assert event['exit_reason'] == 'P&L TSL'
    assert event['exit_time'] == NEXT+timedelta(minutes=2)

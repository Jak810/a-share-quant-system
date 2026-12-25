import unittest
from datetime import date, datetime, timedelta, timezone

from qiyun.auction import (
    AuctionAllocation, AuctionExecution, AuctionObservation, AuctionOrder, AuctionPhase,
    AuctionStatus, Exchange, SessionSpec, execute_auction_orders,
    standard_cn_session_spec, apply_auction_executions,
)
from qiyun.ledger import PaperLedger

TZ = timezone(timedelta(hours=8))
DAY = date(2026, 12, 28)


def dt(day, hour, minute, second=0):
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=TZ)


def order(order_id="o1", *, side="buy", qty=100, phase=AuctionPhase.OPENING,
          submitted=None, signal=None, price=10.0):
    submitted = submitted or dt(DAY, 9, 19)
    signal = signal or dt(date(2026, 12, 25), 15, 0)
    return AuctionOrder(order_id, "600000.SH", Exchange.SSE, phase, side, qty,
                        price, signal, submitted, DAY)


def observation(*, phase=AuctionPhase.OPENING, matched=100, price=10.0,
                up=False, down=False):
    uncross = dt(DAY, 9, 25) if phase is AuctionPhase.OPENING else dt(DAY, 15, 0)
    return AuctionObservation(Exchange.SSE, phase, DAY, uncross,
                              uncross + timedelta(seconds=1), "auction_feed",
                              price if matched else None, matched, up, down)


def allocation(order_id="o1", qty=100, price=10.0):
    return AuctionAllocation(order_id, qty, price if qty else None,
                             "order_allocation_feed", dt(DAY, 9, 25, 1))


class AuctionEngineTests(unittest.TestCase):
    def setUp(self):
        self.spec = standard_cn_session_spec(
            Exchange.SSE, version="SSE-2026.12", effective_from=date(2026, 1, 1)
        )

    def test_versioned_spec_is_effective_dated_and_cancel_freeze_is_explicit(self):
        self.assertTrue(self.spec.applies_on(DAY))
        self.assertFalse(self.spec.applies_on(date(2025, 12, 31)))
        from datetime import time
        self.assertTrue(self.spec.cancel_allowed(AuctionPhase.OPENING, time(9, 19)))
        self.assertFalse(self.spec.cancel_allowed(AuctionPhase.OPENING, time(9, 20)))
        self.assertFalse(self.spec.cancel_allowed(AuctionPhase.CLOSING, time(14, 58)))

    def test_full_fill_uses_explicit_order_level_evidence(self):
        result = execute_auction_orders((order(),), observation(),
                                        (allocation(),), self.spec)
        self.assertEqual(result[0].status, AuctionStatus.FILLED)
        self.assertEqual(result[0].filled_quantity, 100)
        self.assertEqual(result[0].execution_source, "order_allocation_feed")

    def test_partial_fill_is_not_promoted_to_full_fill(self):
        result = execute_auction_orders((order(qty=300),), observation(matched=100),
                                        (allocation(qty=100),), self.spec)
        self.assertEqual(result[0].status, AuctionStatus.PARTIAL)
        self.assertEqual(result[0].reason_code, "auction_partial_fill")

    def test_no_match_is_explicit(self):
        result = execute_auction_orders((order(),), observation(matched=0, price=None),
                                        (allocation(qty=0),), self.spec)
        self.assertEqual(result[0].status, AuctionStatus.NO_MATCH)

    def test_missing_order_allocation_evidence_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "每笔订单必须有明确"):
            execute_auction_orders((order(),), observation(), (), self.spec)

    def test_signal_from_same_day_completed_bar_cannot_enter_opening_auction(self):
        late_signal = dt(DAY, 9, 26)
        with self.assertRaisesRegex(ValueError, "信号不得使用撮合结果"):
            execute_auction_orders(
                (order(signal=late_signal, submitted=dt(DAY, 9, 27)),), observation(),
                (allocation(),), self.spec
            )

    def test_submission_after_opening_cutoff_is_rejected(self):
        late_order = order(submitted=dt(DAY, 9, 25))
        with self.assertRaisesRegex(ValueError, "申报时间不在开盘"):
            execute_auction_orders((late_order,), observation(),
                                   (allocation(),), self.spec)

    def test_limit_up_buy_queue_blocks_fills(self):
        with self.assertRaisesRegex(ValueError, "涨跌停队列阻断"):
            execute_auction_orders((order(),), observation(up=True),
                                   (allocation(),), self.spec)

    def test_limit_down_sell_queue_is_reported_without_fill(self):
        sell_order = order(side="sell")
        result = execute_auction_orders(
            (sell_order,), observation(down=True),
            (allocation(qty=0),), self.spec
        )
        self.assertEqual(result[0].status, AuctionStatus.BLOCKED_LIMIT_QUEUE)
        self.assertEqual(result[0].reason_code, "limit_queue_blocked")

    def test_total_allocations_cannot_exceed_auction_matched_volume(self):
        orders = (order("o1"), order("o2"))
        evidence = (allocation("o1", 100), allocation("o2", 100))
        with self.assertRaisesRegex(ValueError, "超过竞价总撮合量"):
            execute_auction_orders(orders, observation(matched=100), evidence, self.spec)

    def test_allocation_price_must_match_uncrossing_price(self):
        with self.assertRaisesRegex(ValueError, "必须与竞价撮合价一致"):
            execute_auction_orders((order(),), observation(),
                                   (allocation(price=10.01),), self.spec)

    def test_exchange_and_version_must_match(self):
        wrong_spec = SessionSpec(Exchange.SZSE, "SZSE-x", date(2026, 1, 1), None)
        with self.assertRaisesRegex(ValueError, "交易所与交易时段规则不匹配"):
            execute_auction_orders((order(),), observation(),
                                   (allocation(),), wrong_spec)

    def test_duplicate_orders_and_allocations_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "订单标识不得重复"):
            execute_auction_orders((order(), order()), observation(),
                                   (allocation(),), self.spec)
        with self.assertRaisesRegex(ValueError, "分配证据不得重复"):
            execute_auction_orders((order(),), observation(),
                                   (allocation(), allocation()), self.spec)

    def test_positive_allocation_is_rejected_when_auction_has_no_match(self):
        with self.assertRaisesRegex(ValueError, "无竞价撮合量"):
            execute_auction_orders((order(),), observation(matched=0, price=None),
                                   (allocation(),), self.spec)

    def test_buy_limit_must_cover_clearing_price(self):
        with self.assertRaisesRegex(ValueError, "买入限价低于"):
            execute_auction_orders((order(price=9.99),), observation(),
                                   (allocation(),), self.spec)

    def test_non_china_timezone_is_rejected(self):
        other_tz = timezone(timedelta(hours=-5))
        with self.assertRaisesRegex(ValueError, r"UTC\+8"):
            order(submitted=datetime(DAY.year, DAY.month, DAY.day, 9, 19, tzinfo=other_tz))

    def test_confirmed_auction_fill_updates_ledger_at_uncrossing_time(self):
        orders = (order(),)
        observed = observation()
        executions = execute_auction_orders(
            orders, observed, (allocation(),), self.spec
        )
        ledger = PaperLedger(100000)
        fills = apply_auction_executions(
            orders, executions, observed, ledger=ledger,
            fee_calculator=lambda side, quantity, price: 0.0,
        )
        self.assertEqual(len(fills), 1)
        self.assertEqual(ledger.quantity("600000.SH"), 100)
        self.assertEqual(ledger.cash, 99000.0)
        self.assertEqual(fills[0].executed_at, dt(DAY, 9, 25))
        self.assertIn("auction:opening_auction:order_allocation_feed", fills[0].source)

    def test_auction_fill_batch_is_atomic_when_later_fill_fails(self):
        orders = (order("o1", qty=10000), order("o2", qty=10000))
        evidence = (allocation("o1", qty=10000), allocation("o2", qty=10000))
        observed = observation(matched=20000)
        executions = execute_auction_orders(
            orders, observed, evidence, self.spec
        )
        ledger = PaperLedger(150000)
        before = (ledger.cash, tuple(ledger.lots), set(ledger.applied_trade_ids),
                  tuple(ledger.fills), ledger.realized_pnl)
        with self.assertRaisesRegex(ValueError, "现金不足"):
            apply_auction_executions(
                orders, executions, observed, ledger=ledger,
                fee_calculator=lambda side, quantity, price: 0.0,
            )
        after = (ledger.cash, tuple(ledger.lots), set(ledger.applied_trade_ids),
                 tuple(ledger.fills), ledger.realized_pnl)
        self.assertEqual(after, before)

    def test_ledger_adapter_rejects_inconsistent_zero_fill_status(self):
        observed = observation()
        orders = (order(),)
        forged = (AuctionExecution(
            "o1", AuctionStatus.FILLED, 0, None, "auction_filled",
            AuctionPhase.OPENING, "allocation_feed",
        ),)
        ledger = PaperLedger(100000)
        with self.assertRaisesRegex(ValueError, "零成交数量与竞价执行状态不一致"):
            apply_auction_executions(
                orders, forged, observed, ledger=ledger,
                fee_calculator=lambda side, quantity, price: 0.0,
            )
        self.assertEqual(ledger.cash, 100000.0)
        self.assertEqual(ledger.quantity("600000.SH"), 0)


if __name__ == "__main__":
    unittest.main()

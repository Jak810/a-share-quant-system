import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.database_recovery import backup_database, check_database
from qiyun.exit_intent import (
    CANCEL_OPERATOR,
    CANCEL_STRATEGY,
    EVENT_COMPLETED,
    EVENT_INTENT_CANCELLED,
    EVENT_ORDER_CANCELLED,
    EVENT_ORDER_REJECTED,
    EVENT_PARTIAL_FILL,
    EVENT_RECOVERED,
    EVENT_RETRY,
    ExitIntentStore,
    INTENT_ACTIVE,
    INTENT_CANCELLED,
    INTENT_COMPLETED,
    ORDER_BLOCKED,
    ORDER_CANCELLED,
    ORDER_FILLED,
    ORDER_PARTIAL,
    ORDER_REJECTED,
)


UTC = timezone.utc


def ts(day=2, hour=10):
    return datetime(2026, 1, day, hour, 0, tzinfo=UTC)


class ExitIntentStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "exit-intents.sqlite"
        self.store = ExitIntentStore(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def _intent(self, intent_id="exit-1", qty=200):
        return self.store.create_intent(
            intent_id=intent_id, account_id="acct", instrument="600000",
            strategy_id="sma", exit_reason="signal_exit", quantity=qty,
            created_at=ts(1, 15), source_order_id=intent_id,
            order_details={"limit": "market"},
        )

    def test_memory_database_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "持久化"):
            ExitIntentStore(":memory:")

    def test_repeated_limit_rejects_keep_intent_and_retry_next_day(self):
        self._intent()
        self.store.submit_order(
            intent_id="exit-1", order_id="o1", quantity=200,
            submitted_at=ts(2), session_date=date(2026, 1, 2), reason="initial",
        )
        self.store.record_order_outcome(
            order_id="o1", status=ORDER_BLOCKED, occurred_at=ts(2, 15),
            reason="limit_down_sell_blocked",
        )
        self.store.submit_order(
            intent_id="exit-1", order_id="o2", quantity=200,
            submitted_at=ts(3), session_date=date(2026, 1, 3), reason="retry",
        )
        self.store.record_order_outcome(
            order_id="o2", status=ORDER_BLOCKED, occurred_at=ts(3, 15),
            reason="limit_down_sell_blocked",
        )
        intent = self.store.get_intent("exit-1")
        self.assertEqual(intent.status, INTENT_ACTIVE)
        self.assertEqual(intent.remaining_quantity, 200)
        events = [item.event_type for item in self.store.list_audit("exit-1")]
        self.assertIn(EVENT_RETRY, events)
        self.assertEqual(events.count("ORDER_BLOCKED"), 2)

        self.store.submit_order(
            intent_id="exit-1", order_id="o3", quantity=200,
            submitted_at=ts(4), session_date=date(2026, 1, 4), reason="retry",
        )
        self.store.record_order_outcome(
            order_id="o3", status=ORDER_FILLED, occurred_at=ts(4, 15),
            reason="filled", filled_quantity=200,
        )
        still_open = self.store.get_intent("exit-1")
        self.assertEqual(still_open.status, INTENT_ACTIVE)
        self.assertEqual(still_open.remaining_quantity, 0)
        with self.assertRaisesRegex(PermissionError, "不得宣告退出完成"):
            self.store.confirm_position_closed(
                intent_id="exit-1", position_quantity=100, occurred_at=ts(4, 16),
                require_flat=True,
            )
        closed = self.store.confirm_position_closed(
            intent_id="exit-1", position_quantity=0, occurred_at=ts(4, 16),
            require_flat=True,
        )
        self.assertEqual(closed.status, INTENT_COMPLETED)
        self.assertIn(EVENT_COMPLETED, [item.event_type for item in self.store.list_audit("exit-1")])

    def test_partial_fill_updates_remaining_and_blocks_duplicate_open_orders(self):
        self._intent(qty=300)
        self.store.submit_order(
            intent_id="exit-1", order_id="p1", quantity=300,
            submitted_at=ts(2), session_date=date(2026, 1, 2),
        )
        with self.assertRaisesRegex(PermissionError, "未终结订单"):
            self.store.submit_order(
                intent_id="exit-1", order_id="p-dup", quantity=300,
                submitted_at=ts(2, 11), session_date=date(2026, 1, 2),
            )
        self.store.record_order_outcome(
            order_id="p1", status=ORDER_PARTIAL, occurred_at=ts(2, 15),
            reason="partial", filled_quantity=100,
        )
        intent = self.store.get_intent("exit-1")
        self.assertEqual(intent.remaining_quantity, 200)
        self.assertEqual(intent.filled_quantity, 100)
        self.assertEqual(intent.status, INTENT_ACTIVE)
        with self.assertRaisesRegex(ValueError, "超卖"):
            self.store.submit_order(
                intent_id="exit-1", order_id="p2", quantity=300,
                submitted_at=ts(3), session_date=date(2026, 1, 3),
            )
        self.store.submit_order(
            intent_id="exit-1", order_id="p2", quantity=200,
            submitted_at=ts(3), session_date=date(2026, 1, 3),
        )
        self.store.record_order_outcome(
            order_id="p2", status=ORDER_FILLED, occurred_at=ts(3, 15),
            reason="remainder", filled_quantity=200,
        )
        self.assertEqual(self.store.get_intent("exit-1").remaining_quantity, 0)
        self.assertIn(EVENT_PARTIAL_FILL, [item.event_type for item in self.store.list_audit("exit-1")])

    def test_cancelling_order_does_not_cancel_exit_intent(self):
        self._intent()
        self.store.submit_order(
            intent_id="exit-1", order_id="c1", quantity=200,
            submitted_at=ts(2), session_date=date(2026, 1, 2),
        )
        intent = self.store.cancel_order(
            order_id="c1", occurred_at=ts(2, 11), reason="session_end",
            authority="exchange_or_simulator",
        )
        self.assertEqual(intent.status, INTENT_ACTIVE)
        self.assertEqual(intent.remaining_quantity, 200)
        self.assertEqual(self.store.get_order("c1").status, ORDER_CANCELLED)
        events = self.store.list_audit("exit-1")
        self.assertIn(EVENT_ORDER_CANCELLED, [item.event_type for item in events])
        self.assertFalse(events[-1].payload["intent_cancelled"])
        self.store.submit_order(
            intent_id="exit-1", order_id="c2", quantity=200,
            submitted_at=ts(3), session_date=date(2026, 1, 3), reason="retry_after_order_cancel",
        )
        self.assertEqual(self.store.get_intent("exit-1").status, INTENT_ACTIVE)

    def test_strategy_and_operator_can_cancel_intent_but_failed_attempt_cannot(self):
        self._intent()
        self.store.submit_order(
            intent_id="exit-1", order_id="r1", quantity=200,
            submitted_at=ts(2), session_date=date(2026, 1, 2),
        )
        self.store.record_order_outcome(
            order_id="r1", status=ORDER_REJECTED, occurred_at=ts(2, 15),
            reason="exchange_reject",
        )
        self.assertEqual(self.store.get_intent("exit-1").status, INTENT_ACTIVE)
        self.assertIn(EVENT_ORDER_REJECTED, [item.event_type for item in self.store.list_audit("exit-1")])
        with self.assertRaisesRegex(PermissionError, "授权"):
            self.store.cancel_intent(
                intent_id="exit-1", authority="FAILED_ORDER", reason="order_failed",
                occurred_at=ts(2, 16), actor_id="engine",
            )
        cancelled = self.store.cancel_intent(
            intent_id="exit-1", authority=CANCEL_STRATEGY, reason="strategy_withdrawn",
            occurred_at=ts(2, 16), actor_id="sma",
        )
        self.assertEqual(cancelled.status, INTENT_CANCELLED)
        self.assertIn(EVENT_INTENT_CANCELLED, [item.event_type for item in self.store.list_audit("exit-1")])

        self._intent("exit-2")
        operator = self.store.cancel_intent(
            intent_id="exit-2", authority=CANCEL_OPERATOR, reason="manual_cancel",
            occurred_at=ts(3), actor_id="operator-1",
        )
        self.assertEqual(operator.cancel_authority, CANCEL_OPERATOR)

    def test_restart_recovery_and_database_backup_restore_active_intents(self):
        self._intent()
        self.store.submit_order(
            intent_id="exit-1", order_id="live-1", quantity=200,
            submitted_at=ts(2), session_date=date(2026, 1, 2),
        )
        recovered = ExitIntentStore(self.db)
        active = recovered.recover_active_intents(recovered_at=ts(2, 16))
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].remaining_quantity, 200)
        self.assertIn(EVENT_RECOVERED, [item.event_type for item in recovered.list_audit("exit-1")])

        backup = Path(self.tmp.name) / "exit-backup.sqlite"
        report = backup_database(self.db, backup)
        self.assertTrue(report["ok"] if "ok" in report else True)
        self.assertTrue(check_database(backup)["ok"])
        restored = ExitIntentStore(backup)
        self.assertEqual(restored.get_intent("exit-1").remaining_quantity, 200)

    def test_reconciliation_marks_missing_open_orders_unknown_and_blocks_unsafe_retry(self):
        self._intent()
        self.store.submit_order(
            intent_id="exit-1", order_id="ghost", quantity=200,
            submitted_at=ts(2), session_date=date(2026, 1, 2),
        )
        result = self.store.reconcile(
            account_id="acct", positions={"600000": 100},
            open_order_ids=set(), occurred_at=ts(2, 16),
        )
        self.assertFalse(result["safe_to_retry"])
        self.assertTrue(any("remaining_exceeds_position" in item for item in result["findings"]))
        self.assertEqual(self.store.get_order("ghost").status, "UNKNOWN")

    def test_retry_eligibility_respects_t_plus_one_and_limits(self):
        self._intent()
        self.assertEqual(self.store.eligible_retry_quantity(
            intent_id="exit-1", sellable_quantity=0, suspended=False,
            limit_down=False, session_open=True,
        ), 0)
        self.assertEqual(self.store.eligible_retry_quantity(
            intent_id="exit-1", sellable_quantity=200, suspended=False,
            limit_down=True, session_open=True,
        ), 0)
        self.assertEqual(self.store.eligible_retry_quantity(
            intent_id="exit-1", sellable_quantity=200, suspended=False,
            limit_down=False, session_open=True,
        ), 200)


class EventBacktesterExitIntentTests(unittest.TestCase):
    def test_blocked_buy_does_not_drop_later_sell_and_persists_intent(self):
        from qiyun.backtest import EventBacktester, FeeSchedule, HistoricalBar, BacktestOrder
        from qiyun.ledger import Side

        def bar(day, **kw):
            return HistoricalBar("600000", datetime(2026, 1, day, 15, tzinfo=UTC), 10, 10, "test", **kw)

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "bt-exit.sqlite"
            engine = EventBacktester(100000, FeeSchedule(0, 0, 0, 0))
            report = engine.run(
                [bar(1), bar(2, limit_up=True), bar(3), bar(4), bar(5)],
                [
                    BacktestOrder("b1", "600000", Side.BUY, 100, datetime(2026, 1, 1, 15, tzinfo=UTC), "sma"),
                    BacktestOrder("s1", "600000", Side.SELL, 100, datetime(2026, 1, 3, 15, tzinfo=UTC), "sma"),
                ],
                exit_intent_database=db,
            )
            self.assertEqual([trade.side.value for trade in report.trades], ["buy", "sell"])
            self.assertEqual(report.trades[0].executed_at.date(), date(2026, 1, 3))
            self.assertEqual(report.trades[-1].executed_at.date(), date(2026, 1, 4))
            store = ExitIntentStore(db)
            intent = store.get_intent("s1")
            self.assertEqual(intent.status, INTENT_COMPLETED)
            self.assertEqual(intent.remaining_quantity, 0)
            self.assertTrue(store.list_audit("s1"))

    def test_partial_session_cap_retries_remaining_without_oversell(self):
        from qiyun.backtest import EventBacktester, FeeSchedule, HistoricalBar, BacktestOrder
        from qiyun.ledger import Side

        def bar(day):
            return HistoricalBar("600000", datetime(2026, 1, day, 15, tzinfo=UTC), 10, 10, "test")

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "partial.sqlite"
            report = EventBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
                [bar(1), bar(2), bar(3), bar(4)],
                [
                    BacktestOrder("b1", "600000", Side.BUY, 200, datetime(2026, 1, 1, 15, tzinfo=UTC), "sma"),
                    BacktestOrder("s1", "600000", Side.SELL, 200, datetime(2026, 1, 2, 15, tzinfo=UTC), "sma"),
                ],
                exit_intent_database=db,
                session_fill_caps={("600000", date(2026, 1, 3)): 100},
            )
            sells = [trade for trade in report.trades if trade.side == Side.SELL]
            self.assertEqual([trade.quantity for trade in sells], [100, 100])
            self.assertEqual(sum(trade.quantity for trade in sells), 200)
            self.assertEqual(ExitIntentStore(db).get_intent("s1").status, INTENT_COMPLETED)

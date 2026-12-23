"""Multi-process lifecycle transition races for the single-host SQLite reference ledger."""
from __future__ import annotations

import multiprocessing
from pathlib import Path
import tempfile
import unittest

from support.unsafe_builders import (
    reserve_uncontrolled_for_test,
    create_paper_order_uncontrolled_for_test,
)
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.order_lifecycle import OrderLifecycleLedger


def _lifecycle_race_worker(database, order_id, operation, barrier, queue):
    try:
        ledger = OrderLifecycleLedger(database)
        barrier.wait(timeout=20)
        if operation == "cancel":
            result = ledger.request_cancel(order_id, request_id="race-cancel-request")
        elif operation == "unknown":
            result = ledger.mark_unknown(order_id, reason="race-ambiguous-outcome")
        else:
            raise AssertionError("unknown worker operation")
        queue.put(("ok", operation, result.status))
    except Exception as exc:  # expected loser is a rejected state transition
        queue.put(("error", operation, type(exc).__name__, str(exc)))


class OrderLifecycleConcurrencyTests(unittest.TestCase):
    def _prepare(self, database):
        budget = RiskBudgetLedger(database)
        for scope, key, limit in (
            ("ACCOUNT", "*", 100),
            ("ASSET", "STOCK", 80),
            ("STRATEGY", "alpha", 70),
        ):
            budget.configure_limit("acct-race", scope, key, limit)
        reservation = reserve_uncontrolled_for_test(
            budget, account_id="acct-race", asset_type="STOCK",
            strategy_id="alpha", amount=30, idempotency_key="race-reservation",
            policy_id="p1", policy_version="1", policy_sha256="a" * 64,
        )
        orders = OrderLifecycleLedger(database)
        order = create_paper_order_uncontrolled_for_test(
            orders, reservation_id=reservation.reservation_id,
            client_order_id="race-client-order", instrument="600000.SH",
            side="BUY", quantity=100,
        )
        orders.acknowledge(order.order_id, acknowledgement_id="race-ack")
        return budget, orders, reservation, order

    def test_cancel_request_racing_unknown_fails_closed_and_keeps_budget_frozen(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "lifecycle-race.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            ctx = multiprocessing.get_context("fork")
            barrier = ctx.Barrier(2)
            queue = ctx.Queue()
            processes = [
                ctx.Process(target=_lifecycle_race_worker,
                            args=(database, order.order_id, op, barrier, queue))
                for op in ("cancel", "unknown")
            ]
            for process in processes:
                process.start()
            results = [queue.get(timeout=30) for _ in processes]
            for process in processes:
                process.join(timeout=30)
                if process.is_alive():
                    process.terminate()
                    process.join()
                    self.fail("订单生命周期竞争进程未能退出")
                self.assertEqual(process.exitcode, 0)

            # Regardless of lock acquisition order, UNKNOWN is the final state:
            # if cancel wins first, UNKNOWN may follow; if UNKNOWN wins first,
            # the cancel request is rejected. No caller can clear the freeze.
            current = orders.get_order(order.order_id)
            held = budget.get_reservation(reservation.reservation_id)
            self.assertEqual(current.status, "UNKNOWN")
            self.assertEqual(held.status, "UNKNOWN")
            self.assertEqual(held.remaining, 30)
            self.assertEqual(budget.get_state("acct-race", "ACCOUNT", "*").reserved, 30)

            events = orders.list_events(order.order_id)
            event_types = [event["event_type"] for event in events]
            self.assertEqual(event_types.count("ORDER_UNKNOWN_BUDGET_FROZEN"), 1)
            self.assertIn("ACKNOWLEDGED", event_types)
            self.assertIn(sum(1 for result in results if result[0] == "ok"), (1, 2))
            # Both operations succeed only in the serial order CANCEL_PENDING
            # then UNKNOWN. If UNKNOWN wins first, cancel is rejected before mutation.
            self.assertTrue(
                any(result[0] == "ok" and result[1] == "unknown" for result in results)
            )
            self.assertEqual(held.remaining, 30)

    def test_concurrent_unknown_transitions_create_one_freeze_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "duplicate-unknown.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            ctx = multiprocessing.get_context("fork")
            barrier = ctx.Barrier(2)
            queue = ctx.Queue()
            processes = [
                ctx.Process(
                    target=_lifecycle_race_worker,
                    args=(database, order.order_id, "unknown", barrier, queue),
                )
                for _ in range(2)
            ]
            for process in processes:
                process.start()
            results = [queue.get(timeout=30) for _ in processes]
            for process in processes:
                process.join(timeout=30)
                if process.is_alive():
                    process.terminate()
                    process.join()
                    self.fail("重复UNKNOWN竞争进程未能退出")
                self.assertEqual(process.exitcode, 0)

            self.assertEqual(orders.get_order(order.order_id).status, "UNKNOWN")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).status, "UNKNOWN")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 30)
            events = orders.list_events(order.order_id)
            self.assertEqual(
                sum(event["event_type"] == "ORDER_UNKNOWN_BUDGET_FROZEN" for event in events),
                1,
            )
            self.assertEqual(sum(result[0] == "ok" for result in results), 2)


if __name__ == "__main__":
    unittest.main()

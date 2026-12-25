"""Multi-process lifecycle transition and authoritative-report race regressions."""
from __future__ import annotations

from datetime import datetime, timezone
import multiprocessing
import sqlite3
from pathlib import Path
import tempfile
import time
import unittest

from support.unsafe_builders import (
    reserve_uncontrolled_for_test,
    create_paper_order_uncontrolled_for_test,
)
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.order_lifecycle import OrderLifecycleLedger


class _AcceptSyntheticReport:
    """Test-only verifier; never a production trust root."""

    def verify(self, *, source_id, account_id, message, signature):
        return signature.startswith("synthetic-test-signature-")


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
    except Exception as exc:
        queue.put(("error", operation, type(exc).__name__, str(exc)))


def _ack_unknown_race_worker(database, order_id, operation, barrier, queue):
    try:
        ledger = OrderLifecycleLedger(database, clock=time.time)
        barrier.wait(timeout=20)
        if operation == "ack":
            result = ledger.acknowledge(order_id, acknowledgement_id="race-ack-from-created")
        elif operation == "unknown":
            result = ledger.mark_unknown(order_id, reason="ack-unknown-race")
        else:
            raise AssertionError("unknown worker operation")
        queue.put(("ok", operation, result.status))
    except Exception as exc:
        queue.put(("error", operation, type(exc).__name__, str(exc)))


def _terminal_report_race_worker(database, order_id, status, barrier, queue):
    try:
        ledger = OrderLifecycleLedger(
            database,
            authoritative_report_verifier=_AcceptSyntheticReport(),
            clock=time.time,
        )
        if "|" in status:
            status, as_of = status.split("|", 1)
        else:
            as_of = datetime.now(timezone.utc).isoformat()
        barrier.wait(timeout=20)
        result = ledger.apply_authoritative_terminal_report(
            order_id,
            source_id="synthetic-broker-feed",
            source_sequence=77,
            status=status,
            cumulative_filled_quantity=0,
            as_of=as_of,
            nonce="synthetic-nonce-" + status.lower(),
            signature="synthetic-test-signature-" + status.lower(),
        )
        queue.put(("ok", status, result.status))
    except Exception as exc:
        queue.put(("error", status, type(exc).__name__, str(exc)))


def _nonce_replay_race_worker(database, order_id, source_sequence, status, barrier, queue):
    try:
        ledger = OrderLifecycleLedger(
            database,
            authoritative_report_verifier=_AcceptSyntheticReport(),
            clock=time.time,
        )
        as_of = datetime.now(timezone.utc).isoformat()
        barrier.wait(timeout=20)
        result = ledger.apply_authoritative_terminal_report(
            order_id,
            source_id="synthetic-broker-feed",
            source_sequence=source_sequence,
            status=status,
            cumulative_filled_quantity=0,
            as_of=as_of,
            nonce="synthetic-shared-replay-nonce",
            signature="synthetic-test-signature-shared",
        )
        queue.put(("ok", source_sequence, status, result.status))
    except Exception as exc:
        queue.put(("error", source_sequence, status, type(exc).__name__, str(exc)))


def _schema_initialization_worker(database, barrier, queue):
    try:
        barrier.wait(timeout=20)
        RiskBudgetLedger(database)
        OrderLifecycleLedger(database)
        queue.put(("ok",))
    except Exception as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


class OrderLifecycleConcurrencyTests(unittest.TestCase):
    def _prepare(self, database, *, acknowledge=True):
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
        if acknowledge:
            orders.acknowledge(order.order_id, acknowledgement_id="race-ack")
        return budget, orders, reservation, order

    def _run_race(self, database, order_id, operations, worker):
        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(len(operations))
        queue = ctx.Queue()
        processes = [
            ctx.Process(target=worker, args=(database, order_id, operation, barrier, queue))
            for operation in operations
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
        return results

    def test_cancel_request_racing_unknown_fails_closed_and_keeps_budget_frozen(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "lifecycle-race.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            results = self._run_race(
                database, order.order_id, ("cancel", "unknown"), _lifecycle_race_worker
            )
            current = orders.get_order(order.order_id)
            held = budget.get_reservation(reservation.reservation_id)
            self.assertEqual(current.status, "UNKNOWN")
            self.assertEqual(held.status, "UNKNOWN")
            self.assertEqual(held.remaining, 30)
            self.assertEqual(budget.get_state("acct-race", "ACCOUNT", "*").reserved, 30)
            events = orders.list_events(order.order_id)
            event_types = [event["event_type"] for event in events]
            self.assertEqual(event_types.count("ORDER_UNKNOWN_BUDGET_FROZEN"), 1)
            # Either serialized order is valid: cancel then UNKNOWN succeeds
            # twice; UNKNOWN first rejects the later cancel request.
            self.assertIn(sum(result[0] == "ok" for result in results), (1, 2))
            self.assertTrue(any(result[0] == "ok" and result[1] == "unknown" for result in results))

    def test_concurrent_unknown_transitions_create_one_freeze_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "duplicate-unknown.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            results = self._run_race(
                database, order.order_id, ("unknown", "unknown"), _lifecycle_race_worker
            )
            self.assertEqual(orders.get_order(order.order_id).status, "UNKNOWN")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).status, "UNKNOWN")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 30)
            events = orders.list_events(order.order_id)
            self.assertEqual(
                sum(event["event_type"] == "ORDER_UNKNOWN_BUDGET_FROZEN" for event in events),
                1,
            )
            self.assertEqual(sum(result[0] == "ok" for result in results), 2)

    def test_conflicting_concurrent_terminal_reports_lock_account_and_never_double_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "terminal-report-race.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            results = self._run_race(
                database, order.order_id, ("CANCELLED", "REJECTED"),
                _terminal_report_race_worker,
            )
            self.assertEqual(sum(result[0] == "ok" for result in results), 1)
            self.assertEqual(sum(result[0] == "error" for result in results), 1)
            # A same-sequence conflicting signed report is a reconciliation
            # incident even when one report already won the serialized commit.
            with orders._session() as db:
                lock = db.execute(
                    "SELECT locked,reason FROM reconciliation_locks WHERE account_id='acct-race'"
                ).fetchone()
                self.assertIsNotNone(lock)
                self.assertEqual(lock["locked"], 1)
                self.assertIn("报告冲突", lock["reason"])
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM budget_events WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'"
                    ).fetchone()[0],
                    1,
                )
            self.assertIn(orders.get_order(order.order_id).status, {"CANCELLED", "REJECTED"})
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 0)
            self.assertEqual(budget.get_state("acct-race", "ACCOUNT", "*").reserved, 0)


    def test_concurrent_exact_terminal_report_replay_commits_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "terminal-report-exact-replay.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            # Both workers receive the same canonical timestamp, source sequence,
            # nonce, status and signature: this is an exact retry, not a conflict.
            as_of = datetime.now(timezone.utc).isoformat()
            identical_report = "CANCELLED|" + as_of
            results = self._run_race(
                database, order.order_id,
                (identical_report, identical_report),
                _terminal_report_race_worker,
            )
            self.assertEqual(sum(result[0] == "ok" for result in results), 2)
            self.assertTrue(all(result[2] == "CANCELLED" for result in results))
            self.assertEqual(orders.get_order(order.order_id).status, "CANCELLED")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 0)
            for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
                self.assertEqual(budget.get_state("acct-race", scope, key).reserved, 0)
            with orders._session() as db:
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM budget_events WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'"
                    ).fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM lifecycle_events WHERE event_type='AUTHORITATIVE_TERMINAL_CONFIRMED'"
                    ).fetchone()[0],
                    1,
                )


    def test_concurrent_nonce_replay_across_distinct_sequences_locks_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "terminal-report-nonce-race.sqlite3")
            budget, orders, reservation, order = self._prepare(database)
            ctx = multiprocessing.get_context("fork")
            barrier = ctx.Barrier(2)
            queue = ctx.Queue()
            processes = [
                ctx.Process(
                    target=_nonce_replay_race_worker,
                    args=(database, order.order_id, 77, "CANCELLED", barrier, queue),
                ),
                ctx.Process(
                    target=_nonce_replay_race_worker,
                    args=(database, order.order_id, 78, "REJECTED", barrier, queue),
                ),
            ]
            for process in processes:
                process.start()
            results = [queue.get(timeout=30) for _ in processes]
            for process in processes:
                process.join(timeout=30)
                if process.is_alive():
                    process.terminate()
                    process.join()
                    self.fail("nonce重放竞争进程未能退出")
                self.assertEqual(process.exitcode, 0)

            self.assertEqual(sum(result[0] == "ok" for result in results), 1)
            self.assertEqual(sum(result[0] == "error" for result in results), 1)
            with orders._session() as db:
                lock = db.execute(
                    "SELECT locked,reason FROM reconciliation_locks WHERE account_id='acct-race'"
                ).fetchone()
                self.assertIsNotNone(lock)
                self.assertEqual(lock["locked"], 1)
                self.assertIn("nonce重复使用", lock["reason"])
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM budget_events "
                        "WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'"
                    ).fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM lifecycle_events "
                        "WHERE event_type='AUTHORITATIVE_REPORT_NONCE_REPLAY'"
                    ).fetchone()[0],
                    1,
                )
            self.assertIn(orders.get_order(order.order_id).status, {"CANCELLED", "REJECTED"})
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 0)
            self.assertEqual(budget.get_state("acct-race", "ACCOUNT", "*").reserved, 0)


    def test_concurrent_acknowledgement_racing_unknown_never_unfreezes_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "ack-unknown-race.sqlite3")
            budget, orders, reservation, order = self._prepare(database, acknowledge=False)
            results = self._run_race(
                database, order.order_id, ("ack", "unknown"), _ack_unknown_race_worker
            )
            current = orders.get_order(order.order_id)
            held = budget.get_reservation(reservation.reservation_id)
            self.assertEqual(current.status, "UNKNOWN")
            self.assertEqual(held.status, "UNKNOWN")
            self.assertEqual(held.remaining, 30)
            self.assertEqual(budget.get_state("acct-race", "ACCOUNT", "*").reserved, 30)
            events = orders.list_events(order.order_id)
            self.assertEqual(
                sum(event["event_type"] == "ORDER_UNKNOWN_BUDGET_FROZEN" for event in events),
                1,
            )
            self.assertTrue(any(result[0] == "ok" and result[1] == "unknown" for result in results))

    def test_concurrent_fresh_database_schema_initialization_is_serialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "concurrent-schema-init.sqlite3")
            ctx = multiprocessing.get_context("fork")
            workers = 8
            barrier = ctx.Barrier(workers)
            queue = ctx.Queue()
            processes = [
                ctx.Process(
                    target=_schema_initialization_worker,
                    args=(database, barrier, queue),
                )
                for _ in range(workers)
            ]
            for process in processes:
                process.start()
            results = [queue.get(timeout=45) for _ in processes]
            for process in processes:
                process.join(timeout=45)
                if process.is_alive():
                    process.terminate()
                    process.join()
                    self.fail("并发schema初始化进程未能退出")
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(results, [("ok",)] * workers)
            with sqlite3.connect(database) as conn:
                tables = {
                    row[0] for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                self.assertTrue({
                    "budget_limits", "reservations", "budget_events",
                    "lifecycle_orders", "lifecycle_events",
                    "lifecycle_authoritative_reports", "reconciliation_locks",
                }.issubset(tables))
                triggers = {
                    row[0] for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger'"
                    )
                }
                self.assertTrue({
                    "budget_events_no_update", "budget_events_no_delete",
                    "lifecycle_events_no_update", "lifecycle_events_no_delete",
                    "lifecycle_authoritative_reports_no_update",
                    "lifecycle_authoritative_reports_no_delete",
                }.issubset(triggers))


if __name__ == "__main__":
    unittest.main()

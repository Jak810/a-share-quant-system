"""Atomic rollback regression for late failures in terminal-report posting."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from support.unsafe_builders import (
    reserve_uncontrolled_for_test,
    create_paper_order_uncontrolled_for_test,
)
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.order_lifecycle import OrderLifecycleLedger


class _AcceptSyntheticReport:
    """Synthetic test verifier only; not a production trust root."""

    def verify(self, *, source_id, account_id, message, signature):
        return signature == "synthetic-test-signature"


class TerminalReportAtomicityTests(unittest.TestCase):
    def test_late_audit_event_failure_rolls_back_order_report_and_all_budget_tiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "terminal-atomicity.sqlite3"
            budget = RiskBudgetLedger(database)
            for scope, key, limit in (
                ("ACCOUNT", "*", 100),
                ("ASSET", "STOCK", 80),
                ("STRATEGY", "alpha", 70),
            ):
                budget.configure_limit("acct-atomic", scope, key, limit)

            reservation = reserve_uncontrolled_for_test(
                budget,
                account_id="acct-atomic",
                asset_type="STOCK",
                strategy_id="alpha",
                amount=30,
                idempotency_key="atomic-reservation",
                policy_id="p1",
                policy_version="1",
                policy_sha256="a" * 64,
            )
            lifecycle = OrderLifecycleLedger(database)
            order = create_paper_order_uncontrolled_for_test(
                lifecycle,
                reservation_id=reservation.reservation_id,
                client_order_id="atomic-client-order",
                instrument="600000.SH",
                side="BUY",
                quantity=100,
            )
            lifecycle.acknowledge(order.order_id, acknowledgement_id="atomic-ack")
            lifecycle.request_cancel(order.order_id, request_id="atomic-cancel")

            # Inject a failure after the method has changed all three budget
            # tiers, released the reservation, and inserted the signed report.
            # The final append-only lifecycle event is deliberately the failure
            # point; every preceding write must still roll back atomically.
            with sqlite3.connect(database) as conn:
                conn.execute(
                    """CREATE TRIGGER fail_terminal_audit_append
                       BEFORE INSERT ON lifecycle_events
                       WHEN NEW.event_type='AUTHORITATIVE_TERMINAL_CONFIRMED'
                       BEGIN SELECT RAISE(ABORT, 'injected terminal audit failure'); END"""
                )

            verifier = _AcceptSyntheticReport()
            clock = lambda: datetime.now(timezone.utc).timestamp()
            reporting = OrderLifecycleLedger(
                database,
                authoritative_report_verifier=verifier,
                clock=clock,
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected terminal audit failure"):
                reporting.apply_authoritative_terminal_report(
                    order.order_id,
                    source_id="synthetic-broker-feed",
                    source_sequence=1,
                    status="CANCELLED",
                    cumulative_filled_quantity=0,
                    as_of=datetime.now(timezone.utc).isoformat(),
                    nonce="atomic-report-nonce",
                    signature="synthetic-test-signature",
                )

            # The exception path closes the uncommitted SQLite transaction.
            # Re-open through fresh connections and prove no partial posting.
            self.assertEqual(lifecycle.get_order(order.order_id).status, "CANCEL_PENDING")
            held = budget.get_reservation(reservation.reservation_id)
            self.assertEqual(held.status, "OPEN")
            self.assertEqual(held.remaining, 30)
            for scope, key in (
                ("ACCOUNT", "*"),
                ("ASSET", "STOCK"),
                ("STRATEGY", "alpha"),
            ):
                self.assertEqual(
                    budget.get_state("acct-atomic", scope, key).reserved,
                    30,
                )
            with lifecycle._session() as conn:
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute(
                        """SELECT COUNT(*) FROM budget_events
                           WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'"""
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute(
                        """SELECT COUNT(*) FROM lifecycle_events
                           WHERE event_type='AUTHORITATIVE_TERMINAL_CONFIRMED'"""
                    ).fetchone()[0],
                    0,
                )


    def test_budget_release_event_failure_rolls_back_prior_budget_and_order_mutations(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "budget-event-atomicity.sqlite3"
            budget = RiskBudgetLedger(database)
            for scope, key, limit in (
                ("ACCOUNT", "*", 100),
                ("ASSET", "STOCK", 80),
                ("STRATEGY", "alpha", 70),
            ):
                budget.configure_limit("acct-budget-event", scope, key, limit)
            reservation = reserve_uncontrolled_for_test(
                budget, account_id="acct-budget-event", asset_type="STOCK",
                strategy_id="alpha", amount=30, idempotency_key="budget-event-reservation",
                policy_id="p1", policy_version="1", policy_sha256="c" * 64,
            )
            lifecycle = OrderLifecycleLedger(database)
            order = create_paper_order_uncontrolled_for_test(
                lifecycle, reservation_id=reservation.reservation_id,
                client_order_id="budget-event-client", instrument="600000.SH",
                side="BUY", quantity=100,
            )
            lifecycle.acknowledge(order.order_id, acknowledgement_id="budget-event-ack")
            lifecycle.request_cancel(order.order_id, request_id="budget-event-cancel")
            with sqlite3.connect(database) as conn:
                conn.execute(
                    """CREATE TRIGGER fail_budget_release_event
                       BEFORE INSERT ON budget_events
                       WHEN NEW.event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'
                       BEGIN SELECT RAISE(ABORT, 'injected budget event failure'); END"""
                )
            reporting = OrderLifecycleLedger(
                database,
                authoritative_report_verifier=_AcceptSyntheticReport(),
                clock=lambda: datetime.now(timezone.utc).timestamp(),
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected budget event failure"):
                reporting.apply_authoritative_terminal_report(
                    order.order_id,
                    source_id="synthetic-broker-feed",
                    source_sequence=2,
                    status="CANCELLED",
                    cumulative_filled_quantity=0,
                    as_of=datetime.now(timezone.utc).isoformat(),
                    nonce="budget-event-report-nonce",
                    signature="synthetic-test-signature",
                )
            self.assertEqual(lifecycle.get_order(order.order_id).status, "CANCEL_PENDING")
            held = budget.get_reservation(reservation.reservation_id)
            self.assertEqual(held.status, "OPEN")
            self.assertEqual(held.remaining, 30)
            for scope, key in (
                ("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")
            ):
                self.assertEqual(
                    budget.get_state("acct-budget-event", scope, key).reserved, 30
                )
            with lifecycle._session() as conn:
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM budget_events WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'").fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM lifecycle_events WHERE event_type='AUTHORITATIVE_TERMINAL_CONFIRMED'").fetchone()[0],
                    0,
                )


if __name__ == "__main__":
    unittest.main()

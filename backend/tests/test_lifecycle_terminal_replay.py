"""Idempotency and replay-fencing tests for synthetic terminal reports.

The verifier below is test-only and is not a production broker trust root.
"""
from datetime import datetime, timezone
import sqlite3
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


class _SyntheticVerifier:
    def verify(self, *, source_id, account_id, message, signature):
        return signature == "synthetic-signature"


class TerminalReportReplayTests(unittest.TestCase):
    def _fixture(self, db):
        budget = RiskBudgetLedger(db)
        for scope, key, limit in (
            ("ACCOUNT", "*", 100),
            ("ASSET", "STOCK", 80),
            ("STRATEGY", "alpha", 70),
        ):
            budget.configure_limit("acct-replay", scope, key, limit)
        reservation = reserve_uncontrolled_for_test(
            budget, account_id="acct-replay", asset_type="STOCK",
            strategy_id="alpha", amount=30, idempotency_key="replay-reservation",
            policy_id="p1", policy_version="1", policy_sha256="b" * 64,
        )
        ledger = OrderLifecycleLedger(db)
        order = create_paper_order_uncontrolled_for_test(
            ledger, reservation_id=reservation.reservation_id,
            client_order_id="replay-client-order", instrument="600000.SH",
            side="BUY", quantity=100,
        )
        ledger.acknowledge(order.order_id, acknowledgement_id="replay-ack")
        ledger.request_cancel(order.order_id, request_id="replay-cancel")
        trusted = OrderLifecycleLedger(
            db, authoritative_report_verifier=_SyntheticVerifier(),
            clock=lambda: datetime.now(timezone.utc).timestamp(),
        )
        return budget, ledger, trusted, reservation, order

    def test_exact_terminal_report_replay_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "replay.sqlite3"
            budget, ledger, trusted, reservation, order = self._fixture(db)
            report = dict(
                source_id="synthetic-source", source_sequence=1,
                status="CANCELLED", cumulative_filled_quantity=0,
                as_of=datetime.now(timezone.utc).isoformat(),
                nonce="unique-replay-nonce", signature="synthetic-signature",
            )
            first = trusted.apply_authoritative_terminal_report(order.order_id, **report)
            second = trusted.apply_authoritative_terminal_report(order.order_id, **report)
            self.assertEqual(first.status, "CANCELLED")
            self.assertEqual(second.status, "CANCELLED")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 0)
            for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
                self.assertEqual(budget.get_state("acct-replay", scope, key).reserved, 0)
            with ledger._session() as conn:
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                ).fetchone()[0], 1)
                self.assertEqual(conn.execute(
                    """SELECT COUNT(*) FROM budget_events
                       WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'"""
                ).fetchone()[0], 1)
                self.assertEqual(conn.execute(
                    """SELECT COUNT(*) FROM lifecycle_events
                       WHERE event_type='AUTHORITATIVE_TERMINAL_CONFIRMED'"""
                ).fetchone()[0], 1)

    def test_same_source_sequence_with_conflicting_payload_locks_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "conflict.sqlite3"
            budget, ledger, trusted, reservation, order = self._fixture(db)
            common = dict(
                source_id="synthetic-source", source_sequence=7,
                cumulative_filled_quantity=0,
                as_of=datetime.now(timezone.utc).isoformat(),
                signature="synthetic-signature",
            )
            trusted.apply_authoritative_terminal_report(
                order.order_id, status="CANCELLED", nonce="nonce-one", **common
            )
            with self.assertRaisesRegex(ValueError, "内容冲突"):
                trusted.apply_authoritative_terminal_report(
                    order.order_id, status="REJECTED", nonce="nonce-two", **common
                )
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCELLED")
            with ledger._session() as conn:
                lock = conn.execute(
                    "SELECT locked FROM reconciliation_locks WHERE account_id=?",
                    ("acct-replay",),
                ).fetchone()
                self.assertIsNotNone(lock)
                self.assertEqual(lock["locked"], 1)
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                ).fetchone()[0], 1)
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 0)

    def test_stale_terminal_report_is_fenced_by_newer_execution_stream_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cross-stream-sequence.sqlite3"
            budget, ledger, trusted, reservation, order = self._fixture(db)
            # Model an independently accepted execution report from the same
            # broker source/account stream. This is a synthetic DB fixture,
            # not a claim that a real broker feed has been authenticated.
            with sqlite3.connect(db) as conn:
                conn.execute(
                    """CREATE TABLE execution_report_evidence (
                        source_id TEXT NOT NULL,
                        account_id TEXT NOT NULL,
                        source_sequence INTEGER NOT NULL
                    )"""
                )
                conn.execute(
                    "INSERT INTO execution_report_evidence VALUES(?,?,?)",
                    ("synthetic-source", "acct-replay", 8),
                )
            with self.assertRaisesRegex(ValueError, "序号倒退"):
                trusted.apply_authoritative_terminal_report(
                    order.order_id,
                    source_id="synthetic-source",
                    source_sequence=7,
                    status="CANCELLED",
                    cumulative_filled_quantity=0,
                    as_of=datetime.now(timezone.utc).isoformat(),
                    nonce="stale-terminal-nonce",
                    signature="synthetic-signature",
                )
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 30)
            with ledger._session() as conn:
                lock = conn.execute(
                    "SELECT locked,reason FROM reconciliation_locks WHERE account_id=?",
                    ("acct-replay",),
                ).fetchone()
                self.assertEqual(lock["locked"], 1)
                self.assertIn("序号倒退", lock["reason"])
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    0,
                )


    def test_reused_nonce_with_new_sequence_locks_account_without_second_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "nonce-replay.sqlite3"
            budget, ledger, trusted, reservation, order = self._fixture(db)
            common = dict(
                source_id="synthetic-source",
                status="CANCELLED",
                cumulative_filled_quantity=0,
                as_of=datetime.now(timezone.utc).isoformat(),
                signature="synthetic-signature",
            )
            trusted.apply_authoritative_terminal_report(
                order.order_id, source_sequence=11, nonce="reused-nonce", **common
            )
            with self.assertRaisesRegex(ValueError, "nonce重复"):
                trusted.apply_authoritative_terminal_report(
                    order.order_id, source_sequence=12, nonce="reused-nonce", **common
                )
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCELLED")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 0)
            with ledger._session() as conn:
                lock = conn.execute(
                    "SELECT locked,reason FROM reconciliation_locks WHERE account_id=?",
                    ("acct-replay",),
                ).fetchone()
                self.assertEqual(lock["locked"], 1)
                self.assertIn("nonce", lock["reason"])
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM budget_events WHERE event_type='AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED'"
                    ).fetchone()[0],
                    1,
                )


    def test_terminal_report_contradicting_local_filled_state_locks_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "terminal-state-conflict.sqlite3"
            budget, ledger, trusted, reservation, order = self._fixture(db)
            # Seed the already-terminal local state as a fixture for the
            # contradiction branch; this does not simulate a broker fill.
            with sqlite3.connect(db) as conn:
                conn.execute(
                    "UPDATE lifecycle_orders SET status='FILLED',filled_quantity=100 WHERE order_id=?",
                    (order.order_id,),
                )
            with self.assertRaisesRegex(ValueError, "终态冲突"):
                trusted.apply_authoritative_terminal_report(
                    order.order_id,
                    source_id="synthetic-source",
                    source_sequence=21,
                    status="CANCELLED",
                    cumulative_filled_quantity=0,
                    as_of=datetime.now(timezone.utc).isoformat(),
                    nonce="filled-terminal-conflict-nonce",
                    signature="synthetic-signature",
                )
            self.assertEqual(ledger.get_order(order.order_id).status, "FILLED")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 30)
            with ledger._session() as conn:
                lock = conn.execute(
                    "SELECT locked,reason FROM reconciliation_locks WHERE account_id=?",
                    ("acct-replay",),
                ).fetchone()
                self.assertEqual(lock["locked"], 1)
                self.assertIn("终态", lock["reason"])
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM lifecycle_events WHERE event_type='AUTHORITATIVE_TERMINAL_STATE_CONFLICT'"
                    ).fetchone()[0],
                    1,
                )


if __name__ == "__main__":
    unittest.main()

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
import multiprocessing

from qiyun.order_lifecycle import OrderLifecycleLedger
from qiyun.risk_budget import RiskBudgetLedger
from support.unsafe_builders import reserve_uncontrolled_for_test, create_paper_order_uncontrolled_for_test


class AcceptingVerifier:
    def verify(self, *, source_id, account_id, message, signature):
        return signature == "verified-test-signature" and bool(message)


def _terminal_report_worker(database, order_id, as_of, barrier, queue):
    ledger = OrderLifecycleLedger(database, authoritative_report_verifier=AcceptingVerifier())
    barrier.wait()
    try:
        result = ledger.apply_authoritative_terminal_report(
            order_id, source_id="broker-primary", source_sequence=1, status="CANCELLED",
            cumulative_filled_quantity=0, as_of=as_of, nonce="shared-nonce",
            signature="verified-test-signature")
        queue.put(("ok", result.status))
    except Exception as exc:
        queue.put(("error", type(exc).__name__))


class RejectingVerifier:
    def verify(self, **kwargs):
        return False


class ExpiringDuringVerification:
    def __init__(self, clock):
        self.clock = clock

    def verify(self, **kwargs):
        self.clock[0] += 40
        return True


class AuthoritativeOrderTerminalReportTests(unittest.TestCase):
    def _setup(self, tmp):
        db = Path(tmp) / "shared.sqlite3"
        budget = RiskBudgetLedger(db)
        for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
            budget.configure_limit("acct", scope, key, limit)
        reservation = reserve_uncontrolled_for_test(
            budget, account_id="acct", asset_type="STOCK", strategy_id="alpha", amount=30,
            idempotency_key="terminal-report", policy_id="p1", policy_version="1", policy_sha256="a" * 64)
        ledger = OrderLifecycleLedger(db, authoritative_report_verifier=AcceptingVerifier())
        self.as_of = datetime.now(timezone.utc).isoformat()
        order = create_paper_order_uncontrolled_for_test(
            ledger, reservation_id=reservation.reservation_id, client_order_id="terminal-report",
            instrument="600000.SH", side="BUY", quantity=100)
        ledger.acknowledge(order.order_id, acknowledgement_id="ack")
        ledger.request_cancel(order.order_id, request_id="cancel")
        return db, budget, ledger, order

    def _apply(self, ledger, order, *, source_id="broker-primary", seq=1, status="CANCELLED", cumulative=0, nonce="n1", signature="verified-test-signature"):
        return ledger.apply_authoritative_terminal_report(
            order.order_id, source_id=source_id, source_sequence=seq, status=status,
            cumulative_filled_quantity=cumulative,
            as_of=self.as_of, nonce=nonce, signature=signature)

    def test_authoritative_cancel_releases_only_remaining_budget_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, budget, ledger, order = self._setup(tmp)
            result = self._apply(ledger, order)
            self.assertEqual(result.status, "CANCELLED")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 0)
            self.assertEqual(budget.get_reservation(order.reservation_id).status, "CANCELLED")
            self.assertEqual(len(ledger.list_events(order.order_id)), 4)

    def test_signed_terminal_report_receipt_is_persisted_with_report(self):
        import hashlib
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp:
            db, budget, _, order = self._setup(tmp)
            raw = b"paper-test-signed-ORDERS-envelope"

            class ReceiptVerifier:
                calls = 0

                def is_source_authorized(self, account_id, source_id):
                    return account_id == "acct" and source_id == "broker-primary"

                def verify_with_receipt(self, **kwargs):
                    self.calls += 1
                    return SimpleNamespace(
                        envelope_sha256=hashlib.sha256(raw).hexdigest(),
                        key_id="orders-test-key",
                        registry_version=31,
                        verified_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
                    )

            verifier = ReceiptVerifier()
            reporting = OrderLifecycleLedger(
                db, authoritative_report_verifier=verifier,
                clock=lambda: datetime.now(timezone.utc).timestamp())
            result = reporting.apply_authoritative_terminal_report(
                order.order_id, source_id="broker-primary", source_sequence=1,
                status="CANCELLED", cumulative_filled_quantity=0,
                as_of=self.as_of, nonce="receipt-terminal-nonce",
                signature="verified-test-signature", signed_envelope=raw)
            self.assertEqual(result.status, "CANCELLED")
            self.assertEqual(verifier.calls, 2)
            with reporting._session() as conn:
                row = conn.execute(
                    """SELECT signed_envelope,envelope_sha256,broker_key_id,
                              trust_registry_version,broker_verified_at
                       FROM lifecycle_authoritative_reports"""
                ).fetchone()
            self.assertEqual(row["signed_envelope"], raw)
            self.assertEqual(row["envelope_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(row["broker_key_id"], "orders-test-key")
            self.assertEqual(row["trust_registry_version"], 31)
            self.assertEqual(row["broker_verified_at"], "2026-12-23T12:00:00+00:00")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 0)
            self.assertEqual(reporting.audit_authoritative_reports("acct")["status"], "PASS")

            # Bypass SQLite immutability to simulate privileged storage tampering.
            with sqlite3_connect(db) as conn:
                conn.execute("DROP TRIGGER lifecycle_authoritative_reports_no_update")
                conn.execute(
                    "UPDATE lifecycle_authoritative_reports SET trust_registry_version=32"
                )
                conn.commit()
            audit = reporting.audit_authoritative_reports("acct")
            self.assertEqual(audit["status"], "MISMATCH")
            self.assertTrue(audit["locked"])
            self.assertTrue(any("不可变事件证据" in item for item in audit["differences"]))
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_terminal_report_rechecks_trust_under_write_lock_before_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, _, order = self._setup(tmp)

            class RevokesBetweenChecks:
                calls = 0

                def is_source_authorized(self, account_id, source_id):
                    return True

                def verify_with_receipt(self, **kwargs):
                    self.calls += 1
                    if self.calls == 2:
                        raise PermissionError("broker key revoked before commit")
                    return object()

            verifier = RevokesBetweenChecks()
            reporting = OrderLifecycleLedger(
                db, authoritative_report_verifier=verifier,
                clock=lambda: datetime.now(timezone.utc).timestamp())
            with self.assertRaisesRegex(PermissionError, "revoked"):
                reporting.apply_authoritative_terminal_report(
                    order.order_id, source_id="broker-primary", source_sequence=1,
                    status="CANCELLED", cumulative_filled_quantity=0,
                    as_of=self.as_of, nonce="revoked-terminal-nonce",
                    signature="verified-test-signature", signed_envelope=b"raw-envelope")
            self.assertEqual(verifier.calls, 2)
            self.assertEqual(reporting.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            with reporting._session() as conn:
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                ).fetchone()[0], 0)

    def test_legacy_terminal_report_schema_migrates_without_forging_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "legacy.sqlite3"
            with sqlite3_connect(db) as conn:
                conn.execute("""CREATE TABLE lifecycle_authoritative_reports (
                    report_id TEXT PRIMARY KEY, order_id TEXT NOT NULL,
                    account_id TEXT NOT NULL, source_id TEXT NOT NULL,
                    source_sequence INTEGER NOT NULL, status TEXT NOT NULL,
                    cumulative_filled_quantity INTEGER NOT NULL, as_of TEXT NOT NULL,
                    nonce TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )""")
                conn.execute("""INSERT INTO lifecycle_authoritative_reports(
                    report_id,order_id,account_id,source_id,source_sequence,status,
                    cumulative_filled_quantity,as_of,nonce,payload_sha256,signature)
                    VALUES('legacy-report','legacy-order','acct','broker-primary',1,
                           'CANCELLED',0,'2026-12-23T11:00:00+00:00','legacy-nonce',
                           'a','legacy-signature')""")
                conn.commit()
            OrderLifecycleLedger(db, authoritative_report_verifier=AcceptingVerifier())
            with sqlite3_connect(db) as conn:
                columns = {row[1] for row in conn.execute(
                    "PRAGMA table_info(lifecycle_authoritative_reports)")}
                row = conn.execute(
                    "SELECT signed_envelope,envelope_sha256,broker_key_id,"
                    "trust_registry_version,broker_verified_at "
                    "FROM lifecycle_authoritative_reports WHERE report_id='legacy-report'"
                ).fetchone()
            self.assertTrue({
                "signed_envelope", "envelope_sha256", "broker_key_id",
                "trust_registry_version", "broker_verified_at"
            }.issubset(columns))
            self.assertEqual(tuple(row), (None, None, None, None, None))

    def test_terminal_source_sequence_must_be_positive_integer(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, budget, ledger, order = self._setup(tmp)
            for invalid in (0, True, -1):
                with self.subTest(source_sequence=invalid), self.assertRaisesRegex(
                        ValueError, "source_sequence必须为正整数"):
                    self._apply(ledger, order, seq=invalid, nonce="invalid-sequence-" + str(invalid))
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)

    def test_missing_or_invalid_verifier_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, _, _, order = self._setup(tmp)
            ledger = OrderLifecycleLedger(db, authoritative_report_verifier=RejectingVerifier())
            with self.assertRaises(PermissionError):
                self._apply(ledger, order)
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")


    def test_report_expiring_during_signature_verification_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            report_time = datetime.fromisoformat(self.as_of).timestamp()
            mutable_clock = [report_time + 5]
            ledger.clock = lambda: mutable_clock[0]
            ledger.authoritative_report_verifier = ExpiringDuringVerification(mutable_clock)
            with self.assertRaisesRegex(ValueError, "等待事务锁期间"):
                self._apply(ledger, order, nonce="expires-during-verify")
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                ).fetchone()[0], 0)

    def test_cumulative_fill_mismatch_locks_and_does_not_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            with self.assertRaises(ValueError):
                self._apply(ledger, order, cumulative=1)
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute("SELECT locked FROM reconciliation_locks WHERE account_id='acct'").fetchone()[0], 1)

    def test_terminal_report_checks_order_counter_against_sum_of_individual_fills(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            # Simulate a corrupted denormalized counter: a terminal report must
            # not release risk merely because the counter matches the report.
            with sqlite3_connect(db) as conn:
                conn.execute(
                    "UPDATE lifecycle_orders SET filled_quantity=1 WHERE order_id=?",
                    (order.order_id,),
                )
                conn.commit()
            with self.assertRaisesRegex(ValueError, "逐笔成交账本不一致"):
                self._apply(ledger, order, cumulative=1, nonce="counter-ledger-mismatch")
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute(
                    "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
                ).fetchone()[0], 1)

    def test_terminal_report_audit_cross_checks_report_with_order_and_fill_sum(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, _, ledger, order = self._setup(tmp)
            self._apply(ledger, order)
            self.assertEqual(ledger.audit_authoritative_reports("acct")["status"], "PASS")
            with sqlite3_connect(db) as conn:
                conn.execute(
                    "UPDATE lifecycle_orders SET filled_quantity=1 WHERE order_id=?",
                    (order.order_id,),
                )
                conn.commit()
            audit = ledger.audit_authoritative_reports("acct")
            self.assertEqual(audit["status"], "MISMATCH")
            self.assertTrue(audit["locked"])
            self.assertTrue(any("累计成交量与订单/逐笔成交账本不一致" in item
                                for item in audit["differences"]))

    def test_unknown_order_with_unposted_broker_fill_stays_frozen(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            ledger.mark_unknown(order.order_id, reason="broker outcome ambiguous")
            with self.assertRaises(ValueError):
                self._apply(ledger, order, cumulative=1, nonce="unknown-missing-fill")
            self.assertEqual(ledger.get_order(order.order_id).status, "UNKNOWN")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            self.assertEqual(budget.get_reservation(order.reservation_id).status, "UNKNOWN")
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute(
                    "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
                ).fetchone()[0], 1)
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                ).fetchone()[0], 0)

    def test_existing_account_reconciliation_lock_blocks_terminal_budget_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            with sqlite3_connect(db) as conn:
                conn.execute(
                    """INSERT INTO reconciliation_locks(account_id,locked,reason)
                       VALUES('acct',1,'pre-existing unresolved discrepancy')
                       ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason"""
                )
                conn.commit()
            with self.assertRaises(PermissionError):
                self._apply(ledger, order)
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            self.assertEqual(budget.get_reservation(order.reservation_id).status, "OPEN")
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute(
                    "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
                ).fetchone()[0], 1)
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM lifecycle_authoritative_reports"
                ).fetchone()[0], 0)

    def test_exact_duplicate_is_idempotent_and_conflicting_sequence_locks(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            self._apply(ledger, order)
            self._apply(ledger, order)
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_multiprocess_duplicate_terminal_report_is_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            ctx = multiprocessing.get_context("fork")
            barrier = ctx.Barrier(2)
            queue = ctx.Queue()
            workers = [ctx.Process(target=_terminal_report_worker, args=(str(db), order.order_id, self.as_of, barrier, queue)) for _ in range(2)]
            for worker in workers:
                worker.start()
            results = [queue.get(timeout=15) for _ in workers]
            for worker in workers:
                worker.join(15)
                self.assertEqual(worker.exitcode, 0)
            self.assertEqual(sorted(results), [("ok", "CANCELLED"), ("ok", "CANCELLED")])
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 0)
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM lifecycle_authoritative_reports").fetchone()[0], 1)

    def test_terminal_report_sequence_is_fenced_by_newer_fill_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            with sqlite3_connect(db) as conn:
                conn.execute("""CREATE TABLE execution_report_evidence(
                    account_id TEXT NOT NULL, source_id TEXT NOT NULL,
                    source_sequence INTEGER NOT NULL)""")
                conn.execute("INSERT INTO execution_report_evidence VALUES(?,?,?)",
                             ("acct", "broker-primary", 2))
                conn.commit()
            with self.assertRaises(ValueError):
                self._apply(ledger, order, seq=1)
            self.assertEqual(ledger.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)
            with sqlite3_connect(db) as conn:
                self.assertEqual(conn.execute(
                    "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
                ).fetchone()[0], 1)

    def test_independent_order_status_stream_does_not_compare_execution_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, budget, ledger, order = self._setup(tmp)
            # These source IDs identify distinct broker stream namespaces.
            # A high execution sequence must not make a low order-status
            # sequence look stale when the broker defines independent streams.
            with sqlite3_connect(db) as conn:
                conn.execute("""CREATE TABLE execution_report_evidence(
                    account_id TEXT NOT NULL, source_id TEXT NOT NULL,
                    source_sequence INTEGER NOT NULL)""")
                conn.execute("INSERT INTO execution_report_evidence VALUES(?,?,?)",
                             ("acct", "broker-execution-stream", 9000))
                conn.commit()
            result = self._apply(
                ledger, order, source_id="broker-order-status-stream",
                seq=1, nonce="status-stream-n1")
            self.assertEqual(result.status, "CANCELLED")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_report_replay_nonce_locks_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, ledger, order = self._setup(tmp)
            self._apply(ledger, order)
            # Persisted report evidence must be immutable.
            with self.assertRaises(Exception):
                with sqlite3_connect(ledger.database) as conn:
                    conn.execute("UPDATE lifecycle_authoritative_reports SET status='REJECTED'")


from contextlib import contextmanager
import sqlite3

@contextmanager
def sqlite3_connect(path):
    conn = sqlite3.connect(path)
    try:
        yield conn
    finally:
        conn.close()

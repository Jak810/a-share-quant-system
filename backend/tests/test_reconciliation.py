from support.unsafe_builders import reserve_uncontrolled_for_test, create_paper_order_uncontrolled_for_test
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
from hashlib import sha256
import unittest
from typing import get_type_hints

from qiyun.risk_budget import RiskBudgetLedger
from qiyun.order_lifecycle import OrderLifecycleLedger
from qiyun.unified_fill import UnifiedFillCoordinator
from qiyun.reconciliation import EvidenceVerifier, ReconciliationEngine, _snapshot_row
from support.unsafe_builders import HMACFixtureVerifier, HMACFixtureApprovalVerifier


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "shared.sqlite3"
        self.budget = RiskBudgetLedger(self.db)
        self.budget.configure_limit("acct", "ACCOUNT", "*", 100)
        self.budget.configure_limit("acct", "ASSET", "STOCK", 80)
        self.budget.configure_limit("acct", "STRATEGY", "alpha", 70)
        self.orders = OrderLifecycleLedger(self.db)
        self.unified = UnifiedFillCoordinator(self.db)
        self.unified.accounting.open_account("acct", "100000")
        with sqlite3.connect(self.db) as ledger_db:
            ledger_db.execute("UPDATE accounting_accounts SET cash='90000' WHERE account_id='acct'")
            ledger_db.execute("INSERT INTO accounting_lots(lot_id,account_id,instrument,quantity,unit_cost,bought_on,source_fill_id) VALUES('lot-1','acct','600000.SH',100,'100','2026-12-23','fixture-fill')")
        self.verifier = HMACFixtureVerifier({"fixture-broker": b"test-only-fixture-secret"})
        self.approval_verifier = HMACFixtureApprovalVerifier({"risk-a": b"fixture-a", "risk-b": b"fixture-b"})
        self.engine = ReconciliationEngine(
            self.db, self.verifier, approval_verifier=self.approval_verifier,
            required_sources={"ORDERS": "fixture-broker", "FILLS": "fixture-broker",
                              "POSITIONS": "fixture-broker", "CASH": "fixture-broker"},
        )
        self.as_of = datetime.now(timezone.utc).isoformat()

    def tearDown(self): self.tmp.cleanup()

    def report(self, kind, payload, sequence=1, source="fixture-broker"):
        sig = self.verifier.sign(source_id=source, account_id="acct", report_type=kind,
                                 as_of=self.as_of, sequence=sequence, payload=payload)
        return self.engine.import_report(source_id=source, account_id="acct", report_type=kind,
                                          as_of=self.as_of, sequence=sequence, payload=payload, signature=sig)

    def complete_reports(self):
        self.report("ORDERS", {"orders": []})
        self.report("FILLS", {"fills": []})
        self.report("POSITIONS", {"positions": {"600000.SH": 100}})
        self.report("CASH", {"cash": "90000.00"})

    def test_verified_complete_snapshot_passes_and_is_unlocked(self):
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        self.assertEqual(result.status, "PASS")
        self.assertFalse(result.locked)
        self.assertEqual(len(result.report_hashes), 4)

    def test_persistent_local_ledger_is_used_without_caller_snapshot(self):
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "PASS")
        self.assertFalse(result.locked)

    def test_unresolved_late_fill_quarantine_blocks_pass_even_if_reports_match_booked_fills(self):
        self.complete_reports()
        with sqlite3.connect(self.db) as db:
            db.execute(
                """INSERT INTO execution_report_quarantine(
                    fill_id,account_id,order_id,source_id,broker_execution_id,
                    source_sequence,cumulative_filled_quantity,report_sha256,reason
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                ("late-fill", "acct", "cancelled-order", "fixture-broker",
                 "broker-exec-late", 2, 100, "a" * 64, "late fill after cancel"),
            )
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("未解决的券商成交隔离证据" in item for item in result.differences))
        self.assertTrue(self.engine.is_locked("acct"))

    def test_unknown_reservation_blocks_pass_even_when_four_reports_match(self):
        reservation = reserve_uncontrolled_for_test(
            self.budget, account_id="acct", asset_type="STOCK",
            strategy_id="alpha", amount=10, idempotency_key="unknown-reserve",
            policy_id="p1", policy_version="1", policy_sha256="a" * 64,
        )
        with sqlite3.connect(self.db) as db:
            db.execute(
                "UPDATE reservations SET status='UNKNOWN' WHERE reservation_id=?",
                (reservation.reservation_id,),
            )
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("UNKNOWN风险预留" in item for item in result.differences))
        self.assertTrue(self.engine.is_locked("acct"))

    def test_missing_report_fails_closed_and_locks_account(self):
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(result.locked)
        self.assertTrue(self.engine.is_locked("acct"))

    def test_verifier_truthy_non_boolean_result_is_rejected_and_locks(self):
        class TruthyVerifier:
            def verify(self, **kwargs):
                return 1

        engine = ReconciliationEngine(
            self.db, TruthyVerifier(),
            required_sources={"ORDERS": "fixture-broker", "FILLS": "fixture-broker",
                              "POSITIONS": "fixture-broker", "CASH": "fixture-broker"},
        )
        with self.assertRaisesRegex(ValueError, "账户已锁定"):
            engine.import_report(
                source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                as_of=self.as_of, sequence=1, payload={"orders": []}, signature="anything",
            )
        self.assertTrue(engine.is_locked("acct"))
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reconciliation_reports").fetchone()[0], 0)

    def test_verifier_exception_fails_closed_and_locks(self):
        class BrokenVerifier:
            def verify(self, **kwargs):
                raise RuntimeError("private verifier backend detail")

        engine = ReconciliationEngine(
            self.db, BrokenVerifier(),
            required_sources={"ORDERS": "fixture-broker", "FILLS": "fixture-broker",
                              "POSITIONS": "fixture-broker", "CASH": "fixture-broker"},
        )
        with self.assertRaisesRegex(ValueError, "账户已锁定") as raised:
            engine.import_report(
                source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                as_of=self.as_of, sequence=1, payload={"orders": []}, signature="anything",
            )
        self.assertNotIn("private verifier backend detail", str(raised.exception))
        self.assertTrue(engine.is_locked("acct"))
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reconciliation_reports").fetchone()[0], 0)

    def test_bad_signature_locks_account_and_rejects_report(self):
        with self.assertRaisesRegex(ValueError, "签名/来源认证失败"):
            self.engine.import_report(source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                                      as_of=self.as_of, sequence=1, payload={"orders": []}, signature="bad")
        self.assertTrue(self.engine.is_locked("acct"))

    def test_duplicate_report_is_idempotent(self):
        first = self.report("ORDERS", {"orders": []})
        second = self.report("ORDERS", {"orders": []})
        self.assertEqual(first, second)
        db = sqlite3.connect(self.db)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reconciliation_reports").fetchone()[0], 1)
        finally:
            db.close()

    def test_same_sequence_different_payload_locks_account(self):
        self.report("ORDERS", {"orders": []})
        with self.assertRaisesRegex(ValueError, "内容冲突"):
            self.report("ORDERS", {"orders": [{"order_id": "fake"}]})
        self.assertTrue(self.engine.is_locked("acct"))

    def test_out_of_order_report_locks_account(self):
        self.report("ORDERS", {"orders": []}, sequence=3)
        with self.assertRaisesRegex(ValueError, "序号倒退"):
            self.report("ORDERS", {"orders": []}, sequence=2)
        self.assertTrue(self.engine.is_locked("acct"))

    def test_position_cash_difference_locks_account(self):
        self.complete_reports()
        self.report("POSITIONS", {"positions": {}}, sequence=2)
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(result.locked)
        self.assertTrue(any("positions" in x or "cash" in x for x in result.differences))

    def test_order_difference_detected(self):
        # Independent source claims an order that does not exist in the local lifecycle.
        self.report("ORDERS", {"orders": [{"order_id": "external-only"}]})
        self.report("FILLS", {"fills": []})
        self.report("POSITIONS", {"positions": {"600000.SH": 100}})
        self.report("CASH", {"cash": "90000.00"})
        result = self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("订单状态" in x for x in result.differences))

    def test_locked_account_cannot_create_paper_order(self):
        reservation = reserve_uncontrolled_for_test(self.budget, account_id="acct", asset_type="STOCK", strategy_id="alpha",
                                          amount=10, idempotency_key="r-lock", policy_id="p1",
                                          policy_version="1", policy_sha256="a" * 64)
        self.engine.lock_account("acct", "test mismatch")
        with self.assertRaisesRegex(ValueError, "账户因对账异常"):
            create_paper_order_uncontrolled_for_test(self.orders, reservation_id=reservation.reservation_id,
                                           client_order_id="locked-order", instrument="600000.SH",
                                           side="BUY", quantity=100)

    def test_raw_reports_are_immutable(self):
        self.report("ORDERS", {"orders": []})
        db = sqlite3.connect(self.db)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE reconciliation_reports SET payload='{}'")
        finally:
            db.close()

    def test_future_timestamp_rejected(self):
        future = "2999-01-01T00:00:00+00:00"
        payload = {"orders": []}
        sig = self.verifier.sign(source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                                 as_of=future, sequence=1, payload=payload)
        with self.assertRaisesRegex(ValueError, "未来时间戳"):
            self.engine.import_report(source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                                      as_of=future, sequence=1, payload=payload, signature=sig)



    def test_reconcile_rejects_stale_report_and_locks(self):
        old = "2020-01-01T00:00:00+00:00"
        payload = {"orders": []}
        signature = self.verifier.sign(source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                                       as_of=old, sequence=1, payload=payload)
        self.engine.import_report(source_id="fixture-broker", account_id="acct", report_type="ORDERS",
                                  as_of=old, sequence=1, payload=payload, signature=signature)
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("有效时间窗口" in item for item in result.differences))
        self.assertTrue(self.engine.is_locked("acct"))

    def test_reconcile_rejects_report_time_skew(self):
        from datetime import timedelta
        self.report("ORDERS", {"orders": []})
        base = datetime.now(timezone.utc) - timedelta(seconds=90)
        for kind, payload in (("FILLS", {"fills": []}),
                              ("POSITIONS", {"positions": {}}),
                              ("CASH", {"cash": "100"})):
            stamp = base.isoformat()
            signature = self.verifier.sign(source_id="fixture-broker", account_id="acct", report_type=kind,
                                           as_of=stamp, sequence=1, payload=payload)
            self.engine.import_report(source_id="fixture-broker", account_id="acct", report_type=kind,
                                      as_of=stamp, sequence=1, payload=payload, signature=signature)
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("时间跨度" in item for item in result.differences))

    def test_invalid_cash_payload_fails_closed(self):
        self.complete_reports()
        # A correctly signed report can still contain semantically invalid data.
        stamp = datetime.now(timezone.utc).isoformat()
        payload = {"cash": "NaN"}
        signature = self.verifier.sign(source_id="fixture-broker", account_id="acct", report_type="CASH",
                                       as_of=stamp, sequence=2, payload=payload)
        self.engine.import_report(source_id="fixture-broker", account_id="acct", report_type="CASH",
                                  as_of=stamp, sequence=2, payload=payload, signature=signature)
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("数据结构或数值无效" in item for item in result.differences))

    def test_unpinned_report_sources_cannot_produce_reconciliation_pass(self):
        self.complete_reports()
        unpinned = ReconciliationEngine(
            self.db, self.verifier, approval_verifier=self.approval_verifier,
        )
        result = unpinned.reconcile(
            account_id="acct",
            paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"},
        )
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(result.locked)
        self.assertTrue(any("未配置" in item for item in result.differences))

    def test_non_authoritative_source_sequence_cannot_eclipse_pinned_reports(self):
        self.complete_reports()
        self.verifier.keys["other-source"] = b"other-test-only-secret"
        stamp = datetime.now(timezone.utc).isoformat()
        payload = {"orders": [{"order_id": "untrusted-high-sequence"}]}
        signature = self.verifier.sign(
            source_id="other-source", account_id="acct", report_type="ORDERS",
            as_of=stamp, sequence=999999, payload=payload,
        )
        self.engine.import_report(
            source_id="other-source", account_id="acct", report_type="ORDERS",
            as_of=stamp, sequence=999999, payload=payload, signature=signature,
        )

        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "PASS")
        self.assertFalse(result.locked)
        self.assertEqual(len(result.report_hashes), 4)

    def test_configured_report_source_policy_is_enforced(self):
        self.complete_reports()
        strict = ReconciliationEngine(self.db, self.verifier, approval_verifier=self.approval_verifier,
                                       required_sources={"ORDERS": "fixture-broker", "FILLS": "fixture-broker",
                                                         "POSITIONS": "other-source", "CASH": "fixture-broker"})
        result = strict.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        self.assertEqual(result.status, "MISMATCH")
        self.assertTrue(any("来源不符合" in item for item in result.differences))

    def test_unlock_hashes_bind_signature_source_and_sequence(self):
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        self.assertEqual(result.status, "PASS")
        # The approval evidence digest is an envelope digest, not the payload digest.
        db = sqlite3.connect(self.db)
        try:
            payload_digest = db.execute("SELECT payload_sha256 FROM reconciliation_reports WHERE report_type='ORDERS'").fetchone()[0]
        finally:
            db.close()
        self.assertNotIn(payload_digest, result.report_hashes)

    def _request_ledger_hash(self, request_id):
        db = sqlite3.connect(self.db)
        try:
            return db.execute("SELECT local_ledger_sha256 FROM unlock_requests WHERE request_id=?", (request_id,)).fetchone()[0]
        finally:
            db.close()

    def test_unlock_requires_pass_reconciliation_and_two_distinct_approvers(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        self.assertEqual(result.status, "PASS")
        self.assertTrue(result.locked, "PASS对账不得自行解锁")
        request_id = self.engine.request_unlock(account_id="acct")
        # A duplicate identity cannot count as a second person.
        message = self.engine.approval_message(request_id=request_id, account_id="acct",
                                               report_hashes=self._request_hashes(request_id), local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-a")
        sig = self.approval_verifier.sign(approver_id="risk-a", message=message)
        self.assertFalse(self.engine.approve_unlock(request_id=request_id, approver_id="risk-a", signature=sig))
        with self.assertRaisesRegex(ValueError, "不能重复计票"):
            self.engine.approve_unlock(request_id=request_id, approver_id="risk-a", signature=sig)
        self.assertTrue(self.engine.is_locked("acct"))

    def _request_hashes(self, request_id):
        db = sqlite3.connect(self.db)
        try:
            return db.execute("SELECT report_hashes FROM unlock_requests WHERE request_id=?", (request_id,)).fetchone()[0]
        finally:
            db.close()

    def test_two_distinct_signed_approvals_unlock_atomically(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        request_id = self.engine.request_unlock(account_id="acct")
        report_hashes = self._request_hashes(request_id)
        for approver in ("risk-a", "risk-b"):
            message = self.engine.approval_message(request_id=request_id, account_id="acct",
                                                   report_hashes=report_hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id=approver)
            signature = self.approval_verifier.sign(approver_id=approver, message=message)
            unlocked = self.engine.approve_unlock(request_id=request_id, approver_id=approver, signature=signature)
        self.assertTrue(unlocked)
        self.assertFalse(self.engine.is_locked("acct"))
        db = sqlite3.connect(self.db)
        try:
            self.assertEqual(db.execute("SELECT status FROM unlock_requests WHERE request_id=?", (request_id,)).fetchone()[0], "APPROVED")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reconciliation_audit_events WHERE request_id=?", (request_id,)).fetchone()[0], 4)
        finally:
            db.close()

    def test_unlock_rejected_when_reports_expire_between_approvals(self):
        from datetime import timedelta
        now = [datetime.now(timezone.utc)]
        self.engine = ReconciliationEngine(self.db, self.verifier,
                                           approval_verifier=self.approval_verifier,
                                           max_report_age_seconds=300,
                                           clock=lambda: now[0],
                                           required_sources={"ORDERS": "fixture-broker", "FILLS": "fixture-broker",
                                                             "POSITIONS": "fixture-broker", "CASH": "fixture-broker"})
        self.as_of = now[0].isoformat()
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        self.assertEqual(result.status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        report_hashes = self._request_hashes(request_id)
        message = self.engine.approval_message(request_id=request_id, account_id="acct",
                                               report_hashes=report_hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-a")
        signature = self.approval_verifier.sign(approver_id="risk-a", message=message)
        self.assertFalse(self.engine.approve_unlock(request_id=request_id, approver_id="risk-a", signature=signature))
        now[0] += timedelta(seconds=301)
        message = self.engine.approval_message(request_id=request_id, account_id="acct",
                                               report_hashes=report_hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-b")
        signature = self.approval_verifier.sign(approver_id="risk-b", message=message)
        self.assertFalse(self.engine.approve_unlock(request_id=request_id, approver_id="risk-b", signature=signature))
        self.assertTrue(self.engine.is_locked("acct"))
        db = sqlite3.connect(self.db)
        try:
            self.assertEqual(db.execute("SELECT status FROM unlock_requests WHERE request_id=?", (request_id,)).fetchone()[0], "REJECTED")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reconciliation_audit_events WHERE request_id=? AND event_type='UNLOCK_REJECTED_STALE_EVIDENCE'", (request_id,)).fetchone()[0], 1)
        finally:
            db.close()

    def test_account_lock_status_includes_independent_risk_control_freeze(self):
        self.engine.lock_account("acct", "reconciliation mismatch")
        self.assertTrue(self.engine.is_locked("acct"))
        with sqlite3.connect(self.db) as db:
            db.execute(
                "INSERT INTO risk_control_locks(account_id,locked,reason) VALUES('acct',1,'risk stop')"
            )
            db.execute("UPDATE reconciliation_locks SET locked=0 WHERE account_id='acct'")
        self.assertTrue(self.engine.is_locked("acct"), "风险控制锁仍在时账户不得报告为已解锁")

    def test_reconciliation_unlock_request_rejected_while_risk_control_lock_active(self):
        self.engine.lock_account("acct", "reconciliation mismatch")
        self.complete_reports()
        self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        with sqlite3.connect(self.db) as db:
            db.execute(
                "INSERT INTO risk_control_locks(account_id,locked,reason) VALUES('acct',1,'risk stop')"
            )
        with self.assertRaisesRegex(PermissionError, "独立风险控制冻结"):
            self.engine.request_unlock(account_id="acct")
        self.assertTrue(self.engine.is_locked("acct"))

    def test_risk_freeze_after_first_unlock_approval_blocks_second_approval(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        request_id = self.engine.request_unlock(account_id="acct")
        hashes = self._request_hashes(request_id)
        message_a = self.engine.approval_message(request_id=request_id, account_id="acct",
                                                 report_hashes=hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-a")
        signature_a = self.approval_verifier.sign(approver_id="risk-a", message=message_a)
        self.assertFalse(self.engine.approve_unlock(request_id=request_id, approver_id="risk-a", signature=signature_a))
        with sqlite3.connect(self.db) as db:
            db.execute(
                "INSERT INTO risk_control_locks(account_id,locked,reason) VALUES('acct',1,'new risk stop')"
            )
        message_b = self.engine.approval_message(request_id=request_id, account_id="acct",
                                                 report_hashes=hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-b")
        signature_b = self.approval_verifier.sign(approver_id="risk-b", message=message_b)
        with self.assertRaisesRegex(ValueError, "账户锁状态异常"):
            self.engine.approve_unlock(request_id=request_id, approver_id="risk-b", signature=signature_b)
        self.assertTrue(self.engine.is_locked("acct"))
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM unlock_approvals WHERE request_id=?", (request_id,)
            ).fetchone()[0], 1)

    def test_unlock_rejected_without_approval_verifier(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        request_id = self.engine.request_unlock(account_id="acct")
        no_verifier = ReconciliationEngine(self.db, self.verifier)
        with self.assertRaises(PermissionError):
            no_verifier.approve_unlock(request_id=request_id, approver_id="risk-a", signature="anything")
        self.assertTrue(self.engine.is_locked("acct"))



    def test_new_report_invalidates_pending_unlock_request(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.engine.reconcile(account_id="acct", paper_snapshot={"positions": {"600000.SH": 100}, "cash": "90000.00"})
        request_id = self.engine.request_unlock(account_id="acct")
        # A newer signed report changes the evidence set after the unlock request.
        self.as_of = datetime.now(timezone.utc).isoformat()
        self.report("ORDERS", {"orders": [{"order_id": "new-evidence"}]}, sequence=2)
        hashes = self._request_hashes(request_id)
        message = self.engine.approval_message(request_id=request_id, account_id="acct", report_hashes=hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-a")
        signature = self.approval_verifier.sign(approver_id="risk-a", message=message)
        self.assertFalse(self.engine.approve_unlock(request_id=request_id, approver_id="risk-a", signature=signature))
        message = self.engine.approval_message(request_id=request_id, account_id="acct", report_hashes=hashes, local_ledger_sha256=self._request_ledger_hash(request_id), approver_id="risk-b")
        signature = self.approval_verifier.sign(approver_id="risk-b", message=message)
        with self.assertRaisesRegex(ValueError, "证据已变化"):
            self.engine.approve_unlock(request_id=request_id, approver_id="risk-b", signature=signature)
        self.assertTrue(self.engine.is_locked("acct"))


    def test_local_ledger_fingerprint_is_deterministic_and_account_scoped(self):
        with sqlite3.connect(self.db) as db:
            db.row_factory = sqlite3.Row
            state_a, digest_a = self.engine._local_ledger_snapshot(db, "acct")
            state_a2, digest_a2 = self.engine._local_ledger_snapshot(db, "acct")
            self.assertEqual(digest_a, digest_a2)
            self.assertEqual(state_a, state_a2)
            self.unified.accounting.open_account("other-acct", "5000")
            state_b, digest_b = self.engine._local_ledger_snapshot(db, "other-acct")
            self.assertNotEqual(digest_a, digest_b)

    def test_ledger_change_after_pass_blocks_unlock_request(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        result = self.engine.reconcile(account_id="acct")
        self.assertEqual(result.status, "PASS")
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE accounting_accounts SET cash='89999' WHERE account_id='acct'")
        with self.assertRaisesRegex(ValueError, "本地账本已变化"):
            self.engine.request_unlock(account_id="acct")
        self.assertTrue(self.engine.is_locked("acct"))

    def test_ledger_change_between_two_approvals_blocks_final_unlock(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        msg = self.engine.approval_message(request_id=request_id, account_id="acct",
                                           report_hashes=self._request_hashes(request_id),
                                           local_ledger_sha256=digest, approver_id="risk-a")
        sig = self.approval_verifier.sign(approver_id="risk-a", message=msg)
        self.assertFalse(self.engine.approve_unlock(request_id=request_id, approver_id="risk-a", signature=sig))
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE accounting_lots SET quantity=101 WHERE lot_id='lot-1'")
        msg = self.engine.approval_message(request_id=request_id, account_id="acct",
                                           report_hashes=self._request_hashes(request_id),
                                           local_ledger_sha256=digest, approver_id="risk-b")
        sig = self.approval_verifier.sign(approver_id="risk-b", message=msg)
        with self.assertRaisesRegex(ValueError, "证据已变化"):
            self.engine.approve_unlock(request_id=request_id, approver_id="risk-b", signature=sig)
        self.assertTrue(self.engine.is_locked("acct"))


    def test_quarantine_added_between_unlock_approvals_invalidates_request(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        hashes = self._request_hashes(request_id)
        message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-a")
        signature = self.approval_verifier.sign(approver_id="risk-a", message=message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-a", signature=signature))
        # A newly arrived quarantined broker execution must invalidate the PASS
        # fingerprint even though the original reports and lock row are unchanged.
        with sqlite3.connect(self.db) as db:
            db.execute(
                """INSERT INTO execution_report_quarantine(
                    fill_id,account_id,order_id,source_id,broker_execution_id,
                    source_sequence,cumulative_filled_quantity,report_sha256,reason
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                ("late-fill-after-pass", "acct", "cancelled-order", "fixture-broker",
                 "broker-exec-late-after-pass", 2, 100, "b" * 64, "late fill after PASS"),
            )
        message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-b")
        signature = self.approval_verifier.sign(approver_id="risk-b", message=message)
        with self.assertRaisesRegex(ValueError, "证据已变化"):
            self.engine.approve_unlock(
                request_id=request_id, approver_id="risk-b", signature=signature)
        self.assertTrue(self.engine.is_locked("acct"))

    def test_unknown_reservation_added_between_unlock_approvals_invalidates_request(self):
        reservation = reserve_uncontrolled_for_test(
            self.budget, account_id="acct", asset_type="STOCK",
            strategy_id="alpha", amount=10, idempotency_key="unknown-after-pass",
            policy_id="p1", policy_version="1", policy_sha256="c" * 64,
        )
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        hashes = self._request_hashes(request_id)
        message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-a")
        signature = self.approval_verifier.sign(approver_id="risk-a", message=message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-a", signature=signature))
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE reservations SET status='UNKNOWN' WHERE reservation_id=?",
                       (reservation.reservation_id,))
        message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-b")
        signature = self.approval_verifier.sign(approver_id="risk-b", message=message)
        with self.assertRaisesRegex(ValueError, "证据已变化"):
            self.engine.approve_unlock(
                request_id=request_id, approver_id="risk-b", signature=signature)
        self.assertTrue(self.engine.is_locked("acct"))


    def test_reconciliation_lock_change_between_unlock_approvals_invalidates_request(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        hashes = self._request_hashes(request_id)
        first_message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-a")
        first_signature = self.approval_verifier.sign(
            approver_id="risk-a", message=first_message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-a", signature=first_signature))
        # The operational reconciliation lock is part of the local state:
        # a reason/status mutation after PASS must invalidate the old approval.
        with sqlite3.connect(self.db) as db:
            db.execute(
                "UPDATE reconciliation_locks SET reason=? WHERE account_id=?",
                ("lock evidence changed after first approval", "acct"),
            )
        second_message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-b")
        second_signature = self.approval_verifier.sign(
            approver_id="risk-b", message=second_message)
        with self.assertRaisesRegex(ValueError, "证据已变化"):
            self.engine.approve_unlock(
                request_id=request_id, approver_id="risk-b", signature=second_signature)
        self.assertTrue(self.engine.is_locked("acct"))

    def test_lifecycle_event_added_between_unlock_approvals_invalidates_request(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        hashes = self._request_hashes(request_id)
        first_message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-a")
        first_signature = self.approval_verifier.sign(
            approver_id="risk-a", message=first_message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-a", signature=first_signature))
        # Append-only lifecycle evidence must be covered by the same fingerprint.
        with sqlite3.connect(self.db) as db:
            db.execute(
                """INSERT INTO lifecycle_events(
                    order_id,account_id,event_type,event_key,payload
                ) VALUES(?,?,?,?,?)""",
                ("audit-event-order", "acct", "RECOVERY_EVIDENCE_CHANGED",
                 "test-event-1", "{}"),
            )
        second_message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-b")
        second_signature = self.approval_verifier.sign(
            approver_id="risk-b", message=second_message)
        with self.assertRaisesRegex(ValueError, "证据已变化"):
            self.engine.approve_unlock(
                request_id=request_id, approver_id="risk-b", signature=second_signature)
        self.assertTrue(self.engine.is_locked("acct"))

    def test_revoked_broker_source_key_blocks_final_unlock_approval(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        first_message = self.engine.approval_message(
            request_id=request_id, account_id="acct",
            report_hashes=self._request_hashes(request_id),
            local_ledger_sha256=digest, approver_id="risk-a")
        first_signature = self.approval_verifier.sign(
            approver_id="risk-a", message=first_message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-a", signature=first_signature))
        # Simulate source-key revocation after PASS and first approval.
        self.verifier.keys.pop("fixture-broker")
        second_message = self.engine.approval_message(
            request_id=request_id, account_id="acct",
            report_hashes=self._request_hashes(request_id),
            local_ledger_sha256=digest, approver_id="risk-b")
        second_signature = self.approval_verifier.sign(
            approver_id="risk-b", message=second_message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-b", signature=second_signature))
        with sqlite3.connect(self.db) as db:
            status = db.execute(
                "SELECT status FROM unlock_requests WHERE request_id=?",
                (request_id,)).fetchone()[0]
        self.assertEqual(status, "REJECTED")
        self.assertTrue(self.engine.is_locked("acct"))

    def test_revoked_first_approver_key_blocks_final_unlock(self):
        self.engine.lock_account("acct", "prior mismatch")
        self.complete_reports()
        self.assertEqual(self.engine.reconcile(account_id="acct").status, "PASS")
        request_id = self.engine.request_unlock(account_id="acct")
        digest = self._request_ledger_hash(request_id)
        hashes = self._request_hashes(request_id)
        first_message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-a")
        first_signature = self.approval_verifier.sign(
            approver_id="risk-a", message=first_message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-a", signature=first_signature))
        # Revoke the first approver after their signature was accepted.
        self.approval_verifier.keys.pop("risk-a")
        second_message = self.engine.approval_message(
            request_id=request_id, account_id="acct", report_hashes=hashes,
            local_ledger_sha256=digest, approver_id="risk-b")
        second_signature = self.approval_verifier.sign(
            approver_id="risk-b", message=second_message)
        self.assertFalse(self.engine.approve_unlock(
            request_id=request_id, approver_id="risk-b", signature=second_signature))
        with sqlite3.connect(self.db) as db:
            status = db.execute(
                "SELECT status FROM unlock_requests WHERE request_id=?",
                (request_id,),
            ).fetchone()[0]
        self.assertEqual(status, "REJECTED")
        self.assertTrue(self.engine.is_locked("acct"))

    def test_binary_broker_evidence_is_hashed_in_local_ledger_fingerprint(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        try:
            row = db.execute(
                "SELECT ? AS signed_envelope, ? AS broker_key_id",
                (sqlite3.Binary(b"broker-signed-envelope"), "broker-key-v2"),
            ).fetchone()
            normalized = _snapshot_row(row)
            self.assertEqual(
                normalized["signed_envelope"]["$binary_sha256"],
                sha256(b"broker-signed-envelope").hexdigest(),
            )
            self.assertEqual(
                normalized["signed_envelope"]["$binary_length"],
                len(b"broker-signed-envelope"),
            )
            self.assertEqual(normalized["broker_key_id"], "broker-key-v2")
        finally:
            db.close()

    def test_reconciliation_verifier_protocol_is_resolvable_and_explicit(self):
        annotations = get_type_hints(ReconciliationEngine.__init__)
        self.assertIs(annotations["verifier"], EvidenceVerifier)
        self.assertTrue(callable(getattr(EvidenceVerifier, "verify", None)))


if __name__ == "__main__": unittest.main()

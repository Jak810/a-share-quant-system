"""Read-only, fail-closed recovery-plan contract tests."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from qiyun.unified_fill import UnifiedFillCoordinator
from qiyun.reconciliation_security import SQLiteDurableNonceStore
from qiyun.reconciliation_importer import (
    ReconciliationAuthorizationEnvelope, ReconciliationImportScope,
)
from qiyun.reconciliation_recovery_plan import prepare_recovery_plan, _json_safe
from qiyun.reconciliation_commit_protocol import build_recovery_commit_proposal


NOW = datetime(2026, 12, 23, 10, 0, 30, tzinfo=timezone.utc)


class AcceptAuthorization:
    def verify(self, *, canonical_payload, signature, approver_ids):
        return signature == b"approved-test" and approver_ids == ("alice", "bob")


class AcceptSnapshot:
    def verify_with_receipt(self, *, snapshot, account_id):
        return SimpleNamespace(
            snapshot_sha256=hashlib.sha256(snapshot).hexdigest(),
            key_id="test-key",
            registry_version=1,
            source_id="broker-test",
            verified_at=NOW,
        )


class AcceptBrokerEvidence:
    def verify(self, *, scope, evidence):
        return (scope.account_id == "acct-1"
                and evidence == b"original-broker-signed-envelope")


class RecoveryPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tmp.name) / "paper.sqlite3")
        self.coordinator = UnifiedFillCoordinator(self.database)
        self.nonce_store = SQLiteDurableNonceStore(self.database)
        self.report = {
            "account_id": "acct-1",
            "source_id": "broker-test",
            "broker_execution_id": "exec-1",
            "source_sequence": 7,
            "cumulative_filled_quantity": 25,
            "order_id": "order-1",
            "instrument": "600000.SH",
            "side": "BUY",
            "quantity": 25,
            "price": "10.25",
            "fees": "1.20",
            "executed_at": "2026-12-23T10:00:00+00:00",
            "nonce": "broker-nonce-1",
        }
        self.raw = json.dumps(
            self.report, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.envelope_bytes = b"original-broker-signed-envelope"
        self.envelope_digest = hashlib.sha256(self.envelope_bytes).hexdigest()
        with self.coordinator._session() as db:
            db.execute(
                """INSERT INTO execution_report_quarantine
                   (fill_id,account_id,order_id,source_id,broker_execution_id,
                    source_sequence,cumulative_filled_quantity,report_sha256,reason,
                    evidence_payload,evidence_payload_sha256,signed_envelope,
                    signed_envelope_sha256)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("fill-1", "acct-1", "order-1", "broker-test", "exec-1", 7,
                 25, self.digest, "late/unknown", self.raw, self.digest,
                 self.envelope_bytes, self.envelope_digest),
            )
            self.quarantine_id = db.execute(
                "SELECT quarantine_id FROM execution_report_quarantine"
            ).fetchone()[0]
        baseline = prepare_recovery_plan(
            database=self.database, quarantine_id=self.quarantine_id,
            scope=self.scope(), authorization_envelope=None,
            authorization_verifier=None, broker_snapshot=self.snapshot(),
            snapshot_verifier=AcceptSnapshot(),
            broker_evidence_verifier=AcceptBrokerEvidence(), now=NOW,
        )
        self.recovery_scope_digest = baseline.authorization_scope_digest

    def tearDown(self):
        self.tmp.cleanup()

    def scope(self, **changes):
        values = dict(
            environment="paper", broker_source_id="broker-test",
            account_id="acct-1", order_id="order-1",
            evidence_digest=self.digest, stream_namespace="orders",
            stream_id="stream-1", stream_epoch="2",
        )
        values.update(changes)
        return ReconciliationImportScope(**values)

    def authorization(self):
        return ReconciliationAuthorizationEnvelope(
            environment="paper", broker_source_id="broker-test",
            account_id="acct-1", order_id="order-1",
            evidence_digest=self.digest,
            operation="IMPORT_VERIFIED_MISSING_FILL", quantity_limit=25,
            stream_namespace="orders", stream_id="stream-1", stream_epoch=2,
            not_before="2026-12-23T09:00:00Z",
            expires_at="2026-12-23T11:00:00Z", nonce="approval-nonce-1",
            approver_ids=("alice", "bob"), signature=b"approved-test",
            recovery_plan_digest=self.recovery_scope_digest,
        )

    def snapshot(self, **overrides):
        value = {
            "account_id": "acct-1",
            "source_id": "broker-test",
            "stream_namespace": "orders",
            "stream_id": "stream-1",
            "stream_epoch": 2,
            "source_sequence": 7,
            "source_lineage": ["broker-test", "broker-gateway"],
            "observed_at": "2026-12-23T10:00:00+00:00",
            "coverage": ["cash", "positions", "orders", "open_orders",
                         "fees", "reservations", "risk_budgets"],
            "cash": "100000.00",
            "positions": [],
            "orders": [{
                "order_id": "order-1", "instrument": "600000.SH",
                "side": "BUY", "quantity": 100, "filled_quantity": 25,
                "status": "PARTIALLY_FILLED",
            }],
            "open_orders": [],
            "fees": [],
            "reservations": [],
            "risk_budgets": [],
        }
        value.update(overrides)
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")

    def plan(self, **overrides):
        args = dict(
            database=self.database, quarantine_id=self.quarantine_id,
            scope=self.scope(), authorization_envelope=self.authorization(),
            authorization_verifier=AcceptAuthorization(),
            broker_snapshot=self.snapshot(), snapshot_verifier=AcceptSnapshot(),
            broker_evidence_verifier=AcceptBrokerEvidence(), now=NOW,
        )
        args.update(overrides)
        return prepare_recovery_plan(**args)

    def test_complete_test_evidence_builds_deterministic_non_executable_plan(self):
        first = self.plan()
        second = self.plan()
        self.assertEqual(first.plan_digest, second.plan_digest)
        self.assertFalse(first.executable)
        self.assertEqual(first.ledger_impact_preview["would_add_fill_quantity"], 25)
        self.assertEqual(first.ledger_impact_preview["would_book_price"], "10.25")
        self.assertEqual(first.ledger_impact_preview["would_book_fees"], "1.20")
        self.assertFalse(first.ledger_impact_preview["would_release_reservation"])
        self.assertFalse(first.ledger_impact_preview["would_unlock_account"])
        self.assertFalse(first.ledger_impact_preview["ledger_writes_performed"])
        self.assertTrue(any("WORM" in item for item in first.blockers))
        self.assertTrue(any("KMS/HSM" in item for item in first.blockers))
        self.assertTrue(any(item.startswith("broker-snapshot:") for item in first.evidence_refs))

    def test_atomic_commit_manifest_is_deterministic_and_non_executable(self):
        plan = self.plan()
        first = build_recovery_commit_proposal(plan)
        second = build_recovery_commit_proposal(plan)
        self.assertEqual(first.proposal_digest, second.proposal_digest)
        self.assertFalse(first.commit_enabled)
        self.assertEqual(first.plan_digest, plan.plan_digest)
        self.assertEqual(first.ledger_fingerprint, plan.ledger_fingerprint)
        self.assertIn("accounting_fills", first.write_set)
        self.assertIn("budget_limits", first.write_set)
        self.assertIn("reconciliation_consumed_nonces", first.write_set)
        self.assertIn("recovery_commit_receipts", first.write_set)
        self.assertTrue(any("WORM" in item for item in first.blockers))
        self.assertTrue(any("跨主机" in item for item in first.blockers))
        self.assertTrue(any("same transaction" in item for item in first.invariants))
        with self.assertRaises(PermissionError):
            first.reject_commit_attempt()

    def test_commit_manifest_preview_is_recursively_immutable(self):
        from dataclasses import replace
        plan = replace(
            self.plan(),
            ledger_impact_preview={"nested": {"values": [1, 2]}},
        )
        proposal = build_recovery_commit_proposal(plan)
        with self.assertRaises(TypeError):
            proposal.preview["new"] = "tampered"
        with self.assertRaises(TypeError):
            proposal.preview["nested"]["new"] = "tampered"
        with self.assertRaises(AttributeError):
            proposal.preview["nested"]["values"].append(3)
        self.assertEqual(proposal.preview["nested"]["values"], (1, 2))

    def test_commit_manifest_rejects_an_executable_or_malformed_plan(self):
        from dataclasses import replace
        plan = self.plan()
        with self.assertRaises(PermissionError):
            build_recovery_commit_proposal(replace(plan, executable=True))
        with self.assertRaises(ValueError):
            build_recovery_commit_proposal(replace(plan, plan_digest="not-a-digest"))

    def test_missing_snapshot_receipt_and_authorization_fail_closed(self):
        plan = self.plan(
            authorization_envelope=None, authorization_verifier=None,
            broker_snapshot=self.snapshot(), snapshot_verifier=None,
        )
        self.assertFalse(plan.executable)
        self.assertTrue(any("双人签名授权" in item for item in plan.blockers))
        self.assertTrue(any("快照签名验证器" in item for item in plan.blockers))

    def test_cross_account_scope_is_blocked(self):
        plan = self.plan(scope=self.scope(account_id="other-account"))
        self.assertTrue(any("账户/订单不匹配" in item for item in plan.blockers))
        self.assertFalse(plan.executable)

    def test_tampered_raw_payload_is_blocked(self):
        with self.coordinator._session() as db:
            db.execute("DROP TRIGGER execution_report_quarantine_no_update")
            db.execute(
                "UPDATE execution_report_quarantine SET evidence_payload=? WHERE quarantine_id=?",
                (b'{"tampered":true}', self.quarantine_id),
            )
        plan = self.plan()
        self.assertTrue(any("摘要、内容或授权范围不一致" in item for item in plan.blockers))
        self.assertIsNone(plan.ledger_impact_preview["would_add_fill_quantity"])

    def test_incomplete_or_duplicate_order_snapshot_is_blocked(self):
        snapshot = json.loads(self.snapshot())
        snapshot["coverage"].remove("fees")
        encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
        plan = self.plan(broker_snapshot=encoded)
        self.assertTrue(any("快照不完整" in item for item in plan.blockers))

    def test_broker_evidence_verification_is_mandatory_and_literal_true(self):
        plan = self.plan(broker_evidence_verifier=None)
        self.assertTrue(any("缺少独立券商原始成交" in item for item in plan.blockers))

        class TruthyButNotTrue:
            def verify(self, **kwargs):
                return "verified"

        rejected = self.plan(broker_evidence_verifier=TruthyButNotTrue())
        self.assertTrue(any("独立签名/来源验证失败" in item for item in rejected.blockers))

    def test_duplicate_broker_order_snapshot_is_blocked(self):
        snapshot = json.loads(self.snapshot())
        snapshot["orders"].append(dict(snapshot["orders"][0]))
        encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
        plan = self.plan(broker_snapshot=encoded)
        self.assertTrue(any("order missing/duplicate" in item for item in plan.blockers))

    def test_snapshot_sequence_and_source_lineage_are_required(self):
        stale = self.plan(broker_snapshot=self.snapshot(source_sequence=6))
        self.assertTrue(any("source sequence" in item for item in stale.blockers))
        missing_lineage = self.plan(broker_snapshot=self.snapshot(source_lineage=[]))
        self.assertTrue(any("source lineage" in item for item in missing_lineage.blockers))
        foreign_lineage = self.plan(
            broker_snapshot=self.snapshot(source_lineage=["unrelated-source"])
        )
        self.assertTrue(any("source lineage" in item for item in foreign_lineage.blockers))

    def test_stale_snapshot_is_blocked(self):
        snapshot = json.loads(self.snapshot())
        snapshot["observed_at"] = "2026-12-23T09:00:00+00:00"
        encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
        plan = self.plan(broker_snapshot=encoded)
        self.assertTrue(any("快照不完整" in item for item in plan.blockers))

    def test_plan_is_read_only_and_never_creates_resolution_or_unlock(self):
        with self.coordinator._session() as db:
            before_quarantine = db.execute(
                "SELECT COUNT(*) FROM execution_report_quarantine"
            ).fetchone()[0]
            before_resolutions = db.execute(
                "SELECT COUNT(*) FROM execution_report_quarantine_resolutions"
            ).fetchone()[0]
            before_locks = db.execute(
                "SELECT COUNT(*) FROM reconciliation_locks"
            ).fetchone()[0]
        plan = self.plan()
        with self.coordinator._session() as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_quarantine"
            ).fetchone()[0], before_quarantine)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_quarantine_resolutions"
            ).fetchone()[0], before_resolutions)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM reconciliation_locks"
            ).fetchone()[0], before_locks)
        self.assertFalse(plan.ledger_impact_preview["ledger_writes_performed"])
        self.assertFalse(plan.ledger_impact_preview["would_unlock_account"])

    def test_authorization_is_bound_to_exact_plan_digest(self):
        envelope = self.authorization()
        wrong = type(envelope)(
            **(envelope.__dict__ | {"recovery_plan_digest": "f" * 64})
        )
        plan = self.plan(authorization_envelope=wrong)
        self.assertTrue(any("计划摘要" in item for item in plan.blockers))
        self.assertIsNone(plan.authorization_digest)

    def test_preview_is_immutable(self):
        plan = self.plan()
        with self.assertRaises(TypeError):
            plan.ledger_impact_preview["would_unlock_account"] = True
        with self.assertRaises(TypeError):
            plan.ledger_impact_preview["ledger_counts"]["fills"] = 999

    def test_read_only_plan_does_not_consume_nonce_but_detects_replay(self):
        first = self.plan()
        self.assertEqual(first.authorization_nonce_state, "UNUSED")
        self.assertTrue(self.nonce_store.consume(
            namespace="paper:broker-test:acct-1", nonce="approval-nonce-1",
            authorization_digest="a" * 64,
            expires_at=datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc),
            now=NOW,
        ))
        replay = self.plan()
        self.assertEqual(replay.authorization_nonce_state, "CONSUMED")
        self.assertTrue(any("nonce状态" in item for item in replay.blockers))
        self.assertFalse(replay.executable)

    def test_ledger_value_canonicalization_rejects_nonfinite_and_unknown_values(self):
        with self.assertRaises(ValueError):
            _json_safe(float("nan"))
        with self.assertRaises(ValueError):
            _json_safe(float("inf"))
        with self.assertRaises(TypeError):
            _json_safe(object())

    def test_broker_cash_and_positions_must_match_local_books_plus_missing_fill(self):
        self.coordinator.accounting.open_account("acct-1", "100000.00")
        with self.coordinator._session() as db:
            db.execute(
                """INSERT INTO reservations
                   (reservation_id,account_id,idempotency_key,asset_type,strategy_id,
                    policy_id,policy_version,policy_sha256,amount,remaining,committed,status)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("res-1", "acct-1", "idem-1", "STOCK", "strategy-1",
                 "policy-1", "1", "a" * 64, "1000", "1000", "0", "OPEN"),
            )
            db.execute(
                """INSERT INTO lifecycle_orders
                   (order_id,account_id,reservation_id,client_order_id,request_sha256,
                    instrument,side,quantity,filled_quantity,status,policy_id,
                    policy_version,policy_sha256)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("order-1", "acct-1", "res-1", "client-1", "b" * 64,
                 "600000.SH", "BUY", 100, 0, "CREATED",
                 "policy-1", "1", "a" * 64),
            )
        matching = self.plan(broker_snapshot=self.snapshot(
            cash="99742.55",
            positions=[{"instrument": "600000.SH", "quantity": 25}],
        ))
        self.assertEqual(
            matching.ledger_impact_preview["expected_account_state_after_recovery"],
            {"cash": "99742.55", "positions": {"600000.SH": 25}},
        )
        mismatch = self.plan(broker_snapshot=self.snapshot(
            cash="99742.56",
            positions=[{"instrument": "600000.SH", "quantity": 25}],
        ))
        self.assertTrue(any("现金账本余额" in item or "broker cash differs" in item
                            for item in mismatch.blockers))
        position_mismatch = self.plan(broker_snapshot=self.snapshot(
            cash="99742.55",
            positions=[{"instrument": "600000.SH", "quantity": 24}],
        ))
        self.assertTrue(any("broker positions differ" in item
                            for item in position_mismatch.blockers))

    def test_broker_order_cannot_hide_additional_unreconciled_fills(self):
        plan = self.plan(broker_snapshot=self.snapshot(
            orders=[{
                "order_id": "order-1", "instrument": "600000.SH",
                "side": "BUY", "quantity": 100, "filled_quantity": 26,
                "status": "PARTIALLY_FILLED",
            }],
        ))
        self.assertTrue(any("filled quantity differs" in item for item in plan.blockers))

    def test_open_orders_must_be_a_consistent_subset_of_full_orders(self):
        plan = self.plan(broker_snapshot=self.snapshot(
            open_orders=[{
                "order_id": "order-not-in-snapshot", "instrument": "600000.SH",
                "side": "BUY", "quantity": 100, "filled_quantity": 0,
                "status": "NEW",
            }],
        ))
        self.assertTrue(any("open_orders contains an order absent" in item
                            for item in plan.blockers))

    def test_snapshot_rejects_duplicate_fee_reservation_and_budget_rows(self):
        duplicate = {"fee_id": "fee-1", "amount": "1.00"}
        plan = self.plan(broker_snapshot=self.snapshot(
            fees=[duplicate, duplicate],
        ))
        self.assertTrue(any("fees contains duplicate rows" in item for item in plan.blockers))

    def test_snapshot_rejects_duplicate_logical_fee_ids_with_different_amounts(self):
        plan = self.plan(broker_snapshot=self.snapshot(
            fees=[
                {"fee_id": "fee-1", "amount": "1.00"},
                {"fee_id": "fee-1", "amount": "2.00"},
            ],
        ))
        self.assertTrue(any("fees contains duplicate logical identities" in item
                            for item in plan.blockers))

    def test_snapshot_rejects_reservation_arithmetic_overcommit(self):
        plan = self.plan(broker_snapshot=self.snapshot(
            reservations=[{
                "reservation_id": "res-1", "amount": "100",
                "remaining": "60", "committed": "50", "status": "OPEN",
            }],
        ))
        self.assertTrue(any("reservation remaining plus committed exceeds amount" in item
                            for item in plan.blockers))

    def test_snapshot_rejects_risk_budget_overcommit(self):
        plan = self.plan(broker_snapshot=self.snapshot(
            risk_budgets=[{
                "scope": "ACCOUNT", "scope_key": "acct-1",
                "limit_amount": "100", "reserved_amount": "70",
                "committed_amount": "40",
            }],
        ))
        self.assertTrue(any("risk budget reserved plus committed exceeds limit" in item
                            for item in plan.blockers))

    def test_tampered_account_open_event_is_blocked(self):
        self.coordinator.accounting.open_account("acct-1", "100000.00")
        with self.coordinator._session() as db:
            db.execute("DROP TRIGGER accounting_events_no_update")
            db.execute(
                "UPDATE accounting_events SET payload=? WHERE event_type='ACCOUNT_OPENED'",
                ('{"initial_cash":"99999.00"}',),
            )
        plan = self.plan()
        self.assertTrue(any("会计开户事件与初始资金不一致" in item
                            for item in plan.blockers))

    def test_account_realized_pnl_must_match_fill_detail_sum(self):
        self.coordinator.accounting.open_account("acct-1", "100000.00")
        with self.coordinator._session() as db:
            db.execute(
                "UPDATE accounting_accounts SET realized_pnl='12.50' WHERE account_id='acct-1'"
            )
        plan = self.plan()
        self.assertTrue(any("已实现盈亏" in item for item in plan.blockers))

    def test_cross_ledger_orphan_accounting_fill_is_blocked(self):
        self.coordinator.accounting.open_account("acct-1", "100000.00")
        with self.coordinator._session() as db:
            db.execute(
                """INSERT INTO accounting_fills
                   (fill_id,account_id,instrument,side,quantity,price,fees,executed_at,
                    payload_sha256,realized_pnl)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                ("orphan-fill", "acct-1", "600000.SH", "BUY", 1, "10.00",
                 "0.00", "2026-12-23T09:00:00+00:00", "a" * 64, "0"),
            )
        plan = self.plan()
        self.assertTrue(any("跨账本成交ID不一致" in item for item in plan.blockers))

    def test_recovery_planner_requires_an_existing_persistent_database_file(self):
        for invalid in (":memory:", "file:shared?mode=memory&cache=shared", " "):
            with self.subTest(database=invalid), self.assertRaises(ValueError):
                self.plan(database=invalid)
        with self.assertRaises(TypeError):
            self.plan(database=None)
        with self.assertRaises(FileNotFoundError):
            self.plan(database=str(Path(self.tmp.name) / "missing.sqlite3"))

    def test_unknown_quarantine_id_is_not_guessed(self):
        with self.assertRaises(KeyError):
            self.plan(quarantine_id=999999)


if __name__ == "__main__":
    unittest.main()

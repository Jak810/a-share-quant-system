import tempfile
import unittest
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from dataclasses import replace
from types import SimpleNamespace

from qiyun.paper_order_admission import PaperRiskAuthorization, PaperOrderAdmissionService
from qiyun.paper_review_orchestrator import (
    PaperReviewOrderOrchestrator, StrategyApproval,
)
from qiyun.pretrade_gate import REQUIRED_CHECKS, CheckStatus, EvidenceCheck, build_pretrade_review
from qiyun.integration import IntegratedCycle
from qiyun.models import AuthorizationStage
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.risk_revaluation import CentralRiskRevaluationService
from qiyun.risk_controlled_orders import (
    PortfolioSnapshot, PortfolioRiskInputs, RiskControlledOrderCoordinator,
    snapshot_content_sha256,
)
from qiyun.risk_exposure import Component
from qiyun.unified_portfolio_risk import LiquidityObservation, UnifiedPortfolioRiskLimits
from qiyun.paper_order_admission import PaperOrderAdmissionService
from test_integration import IntegrationTests


class ApprovalVerifier:
    def __init__(self, result=True):
        self.result = result
        self.calls = 0

    def verify(self, *, issuer_id, issuer_role, canonical_payload, signature):
        self.calls += 1
        return self.result


class PaperReviewOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tmp.name) / "paper.sqlite3")
        # Construct a real typed service shell while replacing only the final
        # admission call; this suite isolates the orchestration trust boundary.
        self.admission = object.__new__(PaperOrderAdmissionService)
        self.admission.database = self.database
        self.authorization = PaperRiskAuthorization(
            "auth-1", "paper.test", "PAPER", "acct-1", "order-1",
            "reservation-1", "600000.SH", "BUY", 100, 2000.0, "b" * 64)
        self.admitted = []
        def admit(**kwargs):
            self.admitted.append(kwargs)
            return self.authorization
        self.admission.admit = admit
        self.verifier = ApprovalVerifier()
        self.orchestrator = PaperReviewOrderOrchestrator(
            self.admission, approval_verifier=self.verifier, clock=lambda: 1000.0)
        self.request = {
            "account_id": "acct-1", "asset_type": "STOCK",
            "strategy_id": "alpha-v3", "strategy_version": "3.0.0",
            "strategy_artifact_sha256": "f" * 64,
            "reservation_idempotency_key": "reserve-1",
            "client_order_id": "client-1", "instrument": "600000.SH",
            "side": "BUY", "quantity": 100, "price": "10",
            "stop_price": "9", "snapshot": SimpleNamespace(content_sha256="c" * 64),
        }
        self.cycle = self.make_cycle()
        self.approval = self.make_approval(self.cycle, self.request)

    def tearDown(self):
        self.tmp.cleanup()

    def make_cycle(self, status="READY_FOR_HUMAN_REVIEW"):
        now = datetime.fromtimestamp(1000.0, timezone.utc)
        checks = {
            name: EvidenceCheck(
                CheckStatus.DEFERRED if name in {"central_risk_budget", "exposure_ledgers"}
                else CheckStatus.PASS,
                "e" * 64, now)
            for name in REQUIRED_CHECKS
        }
        review = build_pretrade_review(
            order_intent={"code": "600000.SH", "side": "buy",
                          "shares": 100, "limit_price": 10.0,
                          "reason": "approved setup"},
            checks=checks, stage=AuthorizationStage.PAPER, now=now)
        if status == "BLOCKED":
            review = replace(review, status="BLOCKED")
        return IntegratedCycle(
            status, object(), object(), review, (), (), False, False,
            "PAPER-TEST", "1.0", "d" * 64, AuthorizationStage.PAPER)

    def make_approval(self, cycle, request, issued_at=990.0, expires_at=1100.0):
        review = cycle.review
        payload = {
            "environment": "PAPER",
            "review_id": review.review_id,
            "risk_policy_sha256": cycle.risk_policy_sha256,
            "account_id": request["account_id"],
            "strategy_id": request["strategy_id"],
            "strategy_version": request["strategy_version"],
            "strategy_artifact_sha256": request["strategy_artifact_sha256"],
            "reservation_idempotency_key": request["reservation_idempotency_key"],
            "client_order_id": request["client_order_id"],
            "asset_type": request["asset_type"],
            "instrument": request["instrument"],
            "side": request["side"],
            "quantity": request["quantity"],
            "price": str(request["price"]),
            "stop_price": str(request["stop_price"]),
            "snapshot_sha256": request["snapshot"].content_sha256,
            "issuer_id": "human-approver-7",
            "issuer_role": "STRATEGY_APPROVER",
            "issued_at": issued_at,
            "expires_at": expires_at,
            "nonce": "approval-nonce-001",
        }
        return StrategyApproval(
            "human-approver-7", "STRATEGY_APPROVER", issued_at, expires_at,
            "approval-nonce-001", payload, "detached-signature")

    def test_valid_approval_binds_review_policy_account_strategy_order_and_snapshot(self):
        result = self.orchestrator.admit(
            cycle=self.cycle, approval=self.approval, order_request=self.request)
        self.assertEqual(result.authorization, self.authorization)
        self.assertEqual(result.review_id, self.cycle.review.review_id)
        self.assertEqual(len(result.approval_digest), 64)
        self.assertEqual(len(self.admitted), 1)
        self.assertEqual(self.verifier.calls, 1)
        approval_binding = self.admitted[0]["_approval_binding"]
        self.assertEqual(approval_binding["review_id"], self.cycle.review.review_id)
        self.assertEqual(approval_binding["strategy_artifact_sha256"], "f" * 64)

    def test_duplicate_review_check_cannot_hide_failed_status(self):
        import hashlib
        import json

        review = self.cycle.review
        duplicate_checks = (("market_data", CheckStatus.FAIL.value),) + review.checks
        canonical = {
            "intent": {str(key): repr(value) for key, value in review.order_intent.items()},
            "checks": [(name, status) for name, status in duplicate_checks],
            "created_at": review.created_at.astimezone(timezone.utc).isoformat(),
        }
        forged_review = replace(
            review,
            checks=duplicate_checks,
            review_id=hashlib.sha256(json.dumps(
                canonical, sort_keys=True, ensure_ascii=False, default=str
            ).encode("utf-8")).hexdigest(),
        )
        forged_cycle = replace(self.cycle, review=forged_review)
        approval = self.make_approval(forged_cycle, self.request)

        with self.assertRaisesRegex(PermissionError, "重复"):
            self.orchestrator.admit(
                cycle=forged_cycle, approval=approval, order_request=self.request)
        self.assertEqual(self.verifier.calls, 0)
        self.assertEqual(self.admitted, [])

    def test_review_blocked_rejects_before_verifier_or_admission(self):
        cycle = self.make_cycle("BLOCKED")
        with self.assertRaises(PermissionError):
            self.orchestrator.admit(cycle=cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(self.verifier.calls, 0)
        self.assertEqual(self.admitted, [])

    def test_order_intent_mismatch_rejected(self):
        request = dict(self.request, quantity=200)
        with self.assertRaisesRegex(PermissionError, "人工审查意图不一致"):
            self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                    order_request=request)
        self.assertEqual(self.admitted, [])

    def test_bad_signature_rejected(self):
        self.verifier.result = False
        with self.assertRaisesRegex(PermissionError, "签名或审批人授权"):
            self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(self.admitted, [])

    def test_expired_approval_rejected(self):
        expired = StrategyApproval(
            self.approval.issuer_id, self.approval.issuer_role,
            900.0, 999.0, self.approval.nonce,
            self.approval.payload, self.approval.signature)
        with self.assertRaisesRegex(PermissionError, "已过期"):
            self.orchestrator.admit(cycle=self.cycle, approval=expired,
                                    order_request=self.request)
        self.assertEqual(self.admitted, [])

    def test_non_paper_environment_rejected(self):
        with self.assertRaisesRegex(PermissionError, "仅允许PAPER"):
            self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                    order_request=self.request, environment="MANUAL_LIVE")
        self.assertEqual(self.admitted, [])

    def test_approval_nonce_cannot_be_replayed(self):
        self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                order_request=self.request)
        with self.assertRaisesRegex(PermissionError, "nonce已使用"):
            self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(len(self.admitted), 1)

    def test_nested_review_intent_mutation_is_detected_by_review_digest(self):
        cycle = self.make_cycle()
        cycle.review.order_intent["shares"] = 200
        with self.assertRaisesRegex(PermissionError, "摘要不一致"):
            self.orchestrator.admit(cycle=cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(self.admitted, [])

    def test_live_stage_cycle_is_rejected(self):
        cycle = replace(self.cycle, stage=AuthorizationStage.MANUAL_LIVE)
        with self.assertRaisesRegex(PermissionError, "仅接受PAPER阶段"):
            self.orchestrator.admit(cycle=cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(self.admitted, [])

    def test_client_order_id_is_part_of_signed_approval(self):
        request = dict(self.request, client_order_id="different-client-id")
        with self.assertRaisesRegex(PermissionError, "签名载荷"):
            self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                    order_request=request)
        self.assertEqual(self.admitted, [])

    def test_consumed_approval_nonce_records_are_immutable(self):
        self.orchestrator.admit(cycle=self.cycle, approval=self.approval,
                                order_request=self.request)
        with sqlite3.connect(self.database) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE paper_strategy_approval_nonces SET nonce='changed'")
        with sqlite3.connect(self.database) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM paper_strategy_approval_nonces")

    def test_policy_hash_must_be_present_and_well_formed(self):
        cycle = replace(self.make_cycle(), risk_policy_sha256="not-a-hash")
        with self.assertRaisesRegex(PermissionError, "SHA-256"):
            self.orchestrator.admit(cycle=cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(self.admitted, [])


    def test_integrated_review_human_approval_and_atomic_paper_admission(self):
        integration = IntegrationTests()
        integration.setUp()
        try:
            cycle = integration.run_cycle()
            self.assertEqual(cycle.status, "READY_FOR_HUMAN_REVIEW")
            intent = cycle.review.order_intent
            code = intent["code"]
            now = integration.now.timestamp()
            as_of = datetime.fromtimestamp(now, timezone.utc).date()
            inputs = PortfolioRiskInputs(
                holdings=(), etf_components={},
                security_metadata={
                    code: Component(code, Decimal("1"), "软件", ("软件",))
                },
                liquidity={
                    code: LiquidityObservation(
                        code, Decimal("100000000"), as_of, "paper-e2e", 20)
                },
                correlations=(), as_of=as_of,
                limits=UnifiedPortfolioRiskLimits(
                    max_sector_weight=Decimal("1"),
                    max_theme_weight=Decimal("1")),
            )
            snapshot_base = PortfolioSnapshot(
                "acct", "paper-e2e-source", now, "paper-e2e-snapshot-nonce",
                "1000000", (), "", "paper-e2e-signature", inputs)
            snapshot = replace(
                snapshot_base, content_sha256=snapshot_content_sha256(snapshot_base))

            db_path = str(Path(self.tmp.name) / "integrated-paper.sqlite3")
            budget = RiskBudgetLedger(db_path)
            for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"),
                               ("STRATEGY", "alpha-v3")):
                budget.configure_limit("acct", scope, key, 10_000_000)
            class SnapshotVerifier:
                def verify(self, value):
                    return value.source_signature == "paper-e2e-signature"
            coordinator = RiskControlledOrderCoordinator(
                db_path, risk_service=CentralRiskRevaluationService(integration.policy),
                snapshot_verifier=SnapshotVerifier(), max_snapshot_age_seconds=30,
                clock=lambda: now)
            admission = PaperOrderAdmissionService(
                coordinator, token_secret=b"E" * 32, ttl_seconds=60,
                clock=lambda: now)
            request = {
                "account_id": "acct", "asset_type": "STOCK",
                "strategy_id": "alpha-v3", "strategy_version": "3.0.0",
                "strategy_artifact_sha256": "f" * 64,
                "reservation_idempotency_key": "integrated-paper-reservation",
                "client_order_id": "integrated-paper-client",
                "instrument": code, "side": "BUY",
                "quantity": int(intent["shares"]),
                "price": str(intent["limit_price"]),
                "stop_price": str(integration.refs[code].stop_price),
                "snapshot": snapshot,
            }
            approval = self.make_approval(cycle, request, issued_at=now - 10, expires_at=now + 60)
            orchestrator = PaperReviewOrderOrchestrator(
                admission, approval_verifier=ApprovalVerifier(), clock=lambda: now)
            result = orchestrator.admit(
                cycle=cycle, approval=approval, order_request=request)
            order = coordinator.orders.get_order(result.authorization.order_id)
            self.assertEqual(order.account_id, "acct")
            self.assertEqual(order.instrument, code)
            self.assertEqual(order.status, "CREATED")
            binding = admission.consume(
                result.authorization.token, order_id=result.authorization.order_id,
                account_id="acct")
            self.assertEqual(binding["environment"], "PAPER")
            self.assertEqual(binding["human_approval"]["review_id"], cycle.review.review_id)
            self.assertEqual(binding["human_approval"]["strategy_artifact_sha256"], "f" * 64)
            self.assertEqual(binding["human_approval"]["approval_digest"], result.approval_digest)
            self.assertGreater(
                budget.get_state("acct", "ACCOUNT", "*").reserved, Decimal("0"))
        finally:
            if hasattr(integration, "tearDown"):
                integration.tearDown()


if __name__ == "__main__":
    unittest.main()

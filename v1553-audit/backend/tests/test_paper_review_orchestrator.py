import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from qiyun.paper_order_admission import PaperRiskAuthorization, PaperOrderAdmissionService
from qiyun.paper_review_orchestrator import (
    PaperReviewOrderOrchestrator, StrategyApproval,
)
from qiyun.pretrade_gate import REQUIRED_CHECKS, CheckStatus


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
            "strategy_id": "alpha-v3", "reservation_idempotency_key": "reserve-1",
            "client_order_id": "client-1", "instrument": "600000.SH",
            "side": "BUY", "quantity": 100, "price": "10",
            "stop_price": "9", "snapshot": SimpleNamespace(content_sha256="c" * 64),
        }
        self.cycle = self.make_cycle()
        self.approval = self.make_approval(self.cycle, self.request)

    def tearDown(self):
        self.tmp.cleanup()

    def make_cycle(self, status="READY_FOR_HUMAN_REVIEW"):
        review = SimpleNamespace(
            review_id="a" * 64,
            status=status,
            blockers=(),
            checks=tuple((name, CheckStatus.DEFERRED.value if name in {"central_risk_budget", "exposure_ledgers"} else CheckStatus.PASS.value) for name in REQUIRED_CHECKS),
            order_intent={"code": "600000.SH", "side": "buy",
                          "shares": 100, "limit_price": 10.0, "reason": "approved setup"},
        )
        return SimpleNamespace(
            status=status, review=review, blockers=(),
            order_created=False, broker_authorized=False, stage=__import__("qiyun.models", fromlist=["AuthorizationStage"]).AuthorizationStage.PAPER,
            risk_policy_sha256="d" * 64,
        )

    def make_approval(self, cycle, request):
        review = cycle.review
        payload = {
            "environment": "PAPER",
            "review_id": review.review_id,
            "risk_policy_sha256": cycle.risk_policy_sha256,
            "account_id": request["account_id"],
            "strategy_id": request["strategy_id"],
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
            "issued_at": 990.0,
            "expires_at": 1100.0,
            "nonce": "approval-nonce-001",
        }
        return StrategyApproval(
            "human-approver-7", "STRATEGY_APPROVER", 990.0, 1100.0,
            "approval-nonce-001", payload, "detached-signature")

    def test_valid_approval_binds_review_policy_account_strategy_order_and_snapshot(self):
        result = self.orchestrator.admit(
            cycle=self.cycle, approval=self.approval, order_request=self.request)
        self.assertEqual(result.authorization, self.authorization)
        self.assertEqual(result.review_id, self.cycle.review.review_id)
        self.assertEqual(len(result.approval_digest), 64)
        self.assertEqual(len(self.admitted), 1)
        self.assertEqual(self.verifier.calls, 1)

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

    def test_policy_hash_must_be_present_and_well_formed(self):
        cycle = self.make_cycle()
        cycle.risk_policy_sha256 = "not-a-hash"
        with self.assertRaisesRegex(PermissionError, "SHA-256"):
            self.orchestrator.admit(cycle=cycle, approval=self.approval,
                                    order_request=self.request)
        self.assertEqual(self.admitted, [])


if __name__ == "__main__":
    unittest.main()

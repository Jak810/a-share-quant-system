import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from qiyun.accounting_event_contract import DualApprovalEvidence
from qiyun.mobile_control import MobileControlService
from qiyun.ops_runtime import (
    AlertLog, PersistentScheduler, assert_deployment_isolation, monitor_and_alert,
)
from qiyun.risk_governance import RiskBudget, RiskGovernance
from qiyun.security_controls import (
    HashChainAudit, IdentityDirectory, KeyManagementService, Principal, authorize,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[2]


def approval(approver, nonce, digest):
    return DualApprovalEvidence(
        approver_id=approver, request_sha256=digest,
        approved_at=NOW - timedelta(minutes=1), expires_at=NOW + timedelta(minutes=5),
        nonce=nonce, signature=b"signed",
    )


class GovernanceOpsSecurityMobileTests(unittest.TestCase):
    def test_risk_limits_dual_approval_and_recovery(self):
        budget = RiskBudget(0.02, 0.25, 0.50, {"trend": 0.20})
        gov = RiskGovernance(budget, frozenset({"approver-a", "approver-b"}))
        self.assertTrue(gov.check_order(
            strategy_id="trend", name_weight=0.10, total_exposure=0.30, trade_risk=0.01,
        ).allowed)
        self.assertFalse(gov.check_order(
            strategy_id="trend", name_weight=0.22, total_exposure=0.30, trade_risk=0.01,
        ).allowed)
        with self.assertRaises(ValueError):
            RiskBudget(0.03, 0.25, 0.50, {"trend": 0.2})
        digest = gov.request_change("raise paper report retention")
        same = (approval("approver-a", "n1", digest), approval("approver-a", "n2", digest))
        self.assertFalse(gov.approve_change(
            request_sha256=digest, initiator_id="operator", approvals=same,
            now=NOW, verifier=lambda *_: True,
        ).allowed)
        valid = (approval("approver-a", "n1", digest), approval("approver-b", "n2", digest))
        approved = gov.approve_change(
            request_sha256=digest, initiator_id="operator", approvals=valid,
            now=NOW, verifier=lambda *_: True,
        )
        self.assertTrue(approved.allowed)
        self.assertFalse(approved.live_permission)
        with self.assertRaises(PermissionError):
            gov.request_change("enable live trading")
        gov.record_exception("feed gap")
        self.assertFalse(gov.check_order(
            strategy_id="trend", name_weight=0.1, total_exposure=0.2, trade_risk=0.01,
        ).allowed)
        recovered = gov.recover(
            request_sha256=digest, initiator_id="operator", approvals=valid,
            now=NOW, verifier=lambda *_: True,
        )
        self.assertTrue(recovered.allowed)
        self.assertFalse(gov.halted)

    def test_scheduler_monitor_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            scheduler = PersistentScheduler(Path(tmp) / "jobs.sqlite")
            scheduler.schedule("job-1", NOW, "quality_monitor")
            self.assertEqual(scheduler.due(NOW - timedelta(minutes=1)), ())
            due = scheduler.due(NOW)
            self.assertEqual(due[0].job_id, "job-1")
            scheduler.mark_done("job-1")
            self.assertEqual(scheduler.due(NOW), ())
            alerts = AlertLog()
            report = monitor_and_alert(
                mode="paper", database=None, data_ok=False, alerts=alerts, now=NOW,
            )
            self.assertFalse(report["ok"])
            self.assertEqual(alerts.items[0]["severity"], "critical")
            with self.assertRaises(PermissionError):
                assert_deployment_isolation("live")

    def test_identity_kms_hash_chain_and_access(self):
        directory = IdentityDirectory()
        directory.register(Principal("viewer-1", frozenset({"viewer"})))
        directory.register(Principal("approver-a", frozenset({"approver"})))
        authorize(directory, "viewer-1", "positions")
        with self.assertRaises(PermissionError):
            authorize(directory, "viewer-1", "approve")
        with self.assertRaises(PermissionError):
            KeyManagementService().sign("k1", b"payload")
        audit = HashChainAudit()
        audit.append(at=NOW, actor="approver-a", action="login", payload={"ok": True})
        audit.append(at=NOW, actor="approver-a", action="approve", payload={"ok": True})
        self.assertTrue(audit.verify())
        audit._records[0] = audit._records[0].__class__(
            0, audit._records[0].at, "tampered", audit._records[0].action,
            audit._records[0].payload_sha256, audit._records[0].prev_hash,
            audit._records[0].record_hash,
        )
        self.assertFalse(audit.verify())

    def test_mobile_approval_cannot_enable_live(self):
        directory = IdentityDirectory()
        directory.register(Principal("approver-a", frozenset({"approver"})))
        directory.register(Principal("viewer-1", frozenset({"viewer"})))
        gov = RiskGovernance(RiskBudget(0.02, 0.25, 0.5, {"trend": 0.2}),
                             frozenset({"approver-a", "approver-b"}))
        service = MobileControlService(directory, gov, HashChainAudit())
        view = service.overview("viewer-1", {"cash": 1, "positions": {"600000": 100}})
        self.assertFalse(view["live_permission"])
        digest = gov.request_change("paper halt recovery")
        result = service.submit_approval(
            principal_id="approver-a", request_sha256=digest, initiator_id="operator",
            approvals=(approval("approver-a", "n1", digest), approval("approver-b", "n2", digest)),
            now=NOW, verifier=lambda *_: True,
        )
        self.assertTrue(result["allowed"])
        self.assertFalse(result["live_permission"])
        with self.assertRaises(PermissionError):
            service.enable_live("approver-a")
        html = (ROOT / "mobile" / "index.html").read_text(encoding="utf-8")
        for label in ("持仓", "订单", "告警", "报告", "审批"):
            self.assertIn(label, html)
        worker = (ROOT / "cloudflare" / "worker" / "src" / "index.js").read_text(encoding="utf-8")
        for route in ("/api/positions", "/api/orders", "/api/alerts", "/api/reports", "/api/approvals"):
            self.assertIn(route, worker)
        self.assertIn("live_permission: false", worker)
        self.assertIn("mobile_approvals_disabled", worker)
        self.assertIn("approvals_enabled: false", worker)
        self.assertNotIn("dual_approval_complete", worker)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn('id="approve"', html)

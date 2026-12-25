import unittest
from pathlib import Path
from qiyun.models import Account
from qiyun.risk import RiskEngine


class RiskPolicyRuntimeTests(unittest.TestCase):
    def test_manual_live_without_central_policy_is_denied(self):
        account = Account(100000, 100000, (), 0, 100000)
        result = RiskEngine().evaluate_buy(account, "600000", 10, 9, authorization="manual_live")
        self.assertFalse(result.allowed)
        self.assertIn("中央风险政策", result.reason)

    def test_plaintext_approved_snapshot_is_not_live_authenticated(self):
        from datetime import datetime, timezone
        from types import MappingProxyType
        from qiyun.models import AuthorizationStage, RiskConfig
        from qiyun.risk_policy import RiskPolicySnapshot
        snapshot = RiskPolicySnapshot(
            policy_id="forged-policy", version="1", status="approved",
            config=RiskConfig(), effective_from=datetime(2026, 1, 1, tzinfo=timezone.utc),
            approved_by="claimed-reviewer",
            approved_at=datetime(2025, 12, 31, tzinfo=timezone.utc),
            parameter_status=MappingProxyType({
                "risk_per_trade":"approved", "max_single_name":"approved",
                "max_total_exposure":"approved", "max_stop_distance":"approved",
                "max_daily_loss":"approved", "max_drawdown":"approved", "lot_size":"approved",
            }), content_sha256="a" * 64,
        )
        self.assertTrue(snapshot.fully_approved)
        self.assertFalse(snapshot.live_approved)
        account = Account(100000, 100000, (), 0, 100000)
        result = RiskEngine(policy=snapshot).evaluate_buy(
            account, "600000", 10, 9, authorization="manual_live")
        self.assertFalse(result.allowed)
        self.assertIn("完整批准", result.reason)


if __name__ == "__main__":
    unittest.main()

class PolicyInjectionTests(unittest.TestCase):
    def test_conflicting_config_and_policy_rejected(self):
        from datetime import datetime, timezone
        from qiyun.models import AuthorizationStage, RiskConfig
        from qiyun.risk_policy import load_runtime_policy
        from qiyun.allocation import allocate_capital
        from qiyun.portfolio_risk import assess_portfolio_risk
        root = Path(__file__).resolve().parents[2]
        policy = load_runtime_policy(root / "config" / "risk.json",
                                     stage=AuthorizationStage.PAPER,
                                     now=datetime(2026, 12, 21, tzinfo=timezone.utc))
        account = Account(100000, 100000, (), 0, 100000)
        with self.assertRaisesRegex(ValueError, "不得同时"):
            RiskEngine(RiskConfig(), policy=policy)
        with self.assertRaisesRegex(ValueError, "不得同时"):
            allocate_capital(account, (), config=RiskConfig(), policy=policy)
        with self.assertRaisesRegex(ValueError, "不得同时"):
            assess_portfolio_risk(account, {}, config=RiskConfig(), policy=policy)

    def test_policy_loader_returns_content_hash_and_read_only_status(self):
        from datetime import datetime, timezone
        from qiyun.models import AuthorizationStage
        from qiyun.risk_policy import load_runtime_policy
        root = Path(__file__).resolve().parents[2]
        policy = load_runtime_policy(root / "config" / "risk.json",
                                     stage=AuthorizationStage.PAPER,
                                     now=datetime(2026, 12, 21, tzinfo=timezone.utc))
        self.assertEqual(len(policy.content_sha256), 64)
        with self.assertRaises(TypeError):
            policy.parameter_status["risk_per_trade"] = "approved"

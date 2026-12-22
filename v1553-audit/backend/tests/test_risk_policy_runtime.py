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

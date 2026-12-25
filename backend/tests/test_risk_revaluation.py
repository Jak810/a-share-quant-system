import unittest
from datetime import datetime, timezone
from types import MappingProxyType

from qiyun.models import RiskConfig
from qiyun.risk_policy import RiskPolicySnapshot
from qiyun.risk_revaluation import CentralRiskRevaluationService, RiskPosition


def policy():
    return RiskPolicySnapshot(
        policy_id="PAPER-TEST", version="1.0", status="draft", config=RiskConfig(),
        effective_from=None, approved_by=None, approved_at=None,
        parameter_status=MappingProxyType({"risk_per_trade": "unapproved"}),
        content_sha256="a" * 64,
    )


class RiskRevaluationTests(unittest.TestCase):
    def setUp(self):
        self.service = CentralRiskRevaluationService(policy())

    def test_buy_recomputes_risk_and_matches_claim(self):
        result = self.service.revalue(
            instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
            positions=(), account_equity="100000", claimed_risk_amount="101.3")
        self.assertTrue(result.allowed)
        self.assertEqual(str(result.incremental_risk_charge), "101.3000")
        self.assertEqual(result.policy_version, "1.0")

    def test_caller_claim_mismatch_is_denied(self):
        result = self.service.revalue(
            instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
            positions=(), account_equity="100000", claimed_risk_amount="1")
        self.assertFalse(result.allowed)
        self.assertIn("不一致", result.reason)

    def test_sell_does_not_release_more_than_sellable_quantity(self):
        position = RiskPosition("600000.SH", 200, "10", "9", 100)
        with self.assertRaisesRegex(ValueError, "可卖持仓"):
            self.service.revalue(
                instrument="600000.SH", side="SELL", quantity=150, price="10", stop_price="9",
                positions=(position,), account_equity="100000")

    def test_sell_reduces_portfolio_exposure_but_still_charges_costs(self):
        position = RiskPosition("600000.SH", 200, "10", "9", 200)
        result = self.service.revalue(
            instrument="600000.SH", side="SELL", quantity=100, price="10", stop_price="9",
            positions=(position,), account_equity="100000")
        self.assertTrue(result.allowed)
        self.assertEqual(result.portfolio_risk_before, 200)
        self.assertEqual(result.portfolio_risk_after, 100)
        self.assertGreater(result.incremental_risk_charge, 0)

    def test_missing_or_invalid_stop_fails_closed(self):
        position = RiskPosition("000001.SZ", 100, "10", "10", 100)
        with self.assertRaisesRegex(ValueError, "止损价"):
            self.service.revalue(
                instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
                positions=(position,), account_equity="100000")

    def test_bool_and_nonfinite_values_rejected(self):
        with self.assertRaises(ValueError):
            self.service.revalue(
                instrument="600000.SH", side="BUY", quantity=100, price="NaN", stop_price="9",
                positions=(), account_equity="100000")

    def test_deterministic_digest(self):
        kwargs = dict(instrument="600000.SH", side="BUY", quantity=100, price="10",
                      stop_price="9", positions=(), account_equity="100000")
        self.assertEqual(self.service.revalue(**kwargs).digest, self.service.revalue(**kwargs).digest)


if __name__ == "__main__":
    unittest.main()

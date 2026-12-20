import unittest
from datetime import datetime, timedelta, timezone
from qiyun.contracts import (
    QualityStatus, MarketDataContract, DataQualityContract,
    MarketStateContract, OpportunityContract, ResearchReportContract,
    StrategyArtifactContract, DecisionAction, DecisionPlanContract,
    RiskAuthorizationContract, ExecutionReportContract,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)

class ContractTests(unittest.TestCase):
    def test_market_data_requires_aware_timestamp_and_provenance(self):
        with self.assertRaises(ValueError):
            MarketDataContract("1", "600000.SH", "SSE", "1d", datetime(2026, 1, 1), "feed", "CNY", "none", False)
        obj = MarketDataContract("1", "600000.SH", "SSE", "1d", NOW, "feed", "CNY", "none", False, batch_id="b1")
        self.assertEqual(obj.batch_id, "b1")

    def test_rejected_quality_requires_reason(self):
        with self.assertRaises(ValueError):
            DataQualityContract("1", "b1", QualityStatus.REJECTED, NOW, "feed")

    def test_market_state_requires_evidence_and_bounds(self):
        with self.assertRaises(ValueError):
            MarketStateContract("1", NOW, "000300.SH", "neutral", 1.2, 0.5, ("x",), ("b1",))
        with self.assertRaises(ValueError):
            MarketStateContract("1", NOW, "000300.SH", "neutral", .5, .5, (), ("b1",))

    def test_opportunity_requires_invalidation_and_evidence(self):
        with self.assertRaises(ValueError):
            OpportunityContract("1", "600000.SH", NOW, "long", 70, ("s1",), (), "breakdown")

    def test_research_report_requires_evidence(self):
        with self.assertRaises(ValueError):
            ResearchReportContract("1", "r1", NOW, "q", "c", (), (), "research")

    def test_production_strategy_requires_validation_and_approval(self):
        with self.assertRaises(ValueError):
            StrategyArtifactContract("1", "s1", "1.0", "production", "abc", "def", NOW)
        StrategyArtifactContract("1", "s1", "1.0", "production", "abc", "def", NOW, "vr1", "human")

    def test_decision_observe_must_not_have_quantity(self):
        with self.assertRaises(ValueError):
            DecisionPlanContract("1", "d1", "600000.SH", NOW, DecisionAction.OBSERVE, 100, ("watch",))

    def test_manual_live_requires_human_approval(self):
        with self.assertRaises(ValueError):
            RiskAuthorizationContract("1", "a1", NOW, NOW + timedelta(minutes=5), "manual_live", ("600000.SH",), 10000, .5, False, ("single-order approval",))

    def test_auto_authorization_is_not_issued(self):
        with self.assertRaises(ValueError):
            RiskAuthorizationContract("1", "a1", NOW, NOW + timedelta(minutes=5), "guarded_auto", (), 0, 0, True, ())

    def test_execution_report_quantity_and_mode_are_bounded(self):
        with self.assertRaises(ValueError):
            ExecutionReportContract("1", "e1", "d1", NOW, "broker_auto", "filled", 100, 100, 10, 5, "broker")
        with self.assertRaises(ValueError):
            ExecutionReportContract("1", "e1", "d1", NOW, "paper", "filled", 100, 200, 10, 5, "sim")

if __name__ == "__main__":
    unittest.main()

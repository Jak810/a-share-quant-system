import unittest
from datetime import datetime, timezone, timedelta
from qiyun.strategy_adaptation import TradeObservation, StrategyEvidenceStore, propose_regime_weight

class StrategyAdaptationTests(unittest.TestCase):
    def setUp(self):
        self.store = StrategyEvidenceStore()
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def tearDown(self):
        self.store.close()

    def add(self, event, pnl, part="train", regime="risk_on"):
        return self.store.append(TradeObservation(event, "s1", regime,
            self.now + timedelta(days=int(event[1:])), pnl, "batch:abc", part))

    def test_idempotent_and_conflict(self):
        self.assertTrue(self.add("e1", 10))
        self.assertFalse(self.add("e1", 10))
        with self.assertRaises(ValueError): self.add("e1", 11)

    def test_performance_and_drawdown(self):
        self.add("e1", 100); self.add("e2", -50)
        p = self.store.performance("s1", "risk_on", "train")
        self.assertEqual(p.trades, 2)
        self.assertEqual(p.net_pnl, 50)
        self.assertEqual(p.max_drawdown, 0.5)

    def test_no_in_sample_only_weight_increase(self):
        for i in range(35): self.add(f"e{i}", 10, "train")
        proposal = propose_regime_weight(self.store, "s1", "risk_on", .5)
        self.assertEqual(proposal.proposed_weight, .5)
        self.assertIn("insufficient", proposal.status)

    def test_holdout_positive_proposal_is_research_only(self):
        for i in range(35): self.add(f"t{i}", 10, "train")
        for i in range(21): self.add(f"x{i}", 5, "test")
        proposal = propose_regime_weight(self.store, "s1", "risk_on", .5)
        self.assertEqual(proposal.proposed_weight, .55)
        self.assertIn("research_only", proposal.status)

    def test_bad_time_and_nan_rejected(self):
        with self.assertRaises(ValueError):
            TradeObservation("x", "s", "risk_on", datetime.now(), 1, "src")
        with self.assertRaises(ValueError):
            TradeObservation("y", "s", "risk_on", self.now, float("nan"), "src")

if __name__ == "__main__": unittest.main()

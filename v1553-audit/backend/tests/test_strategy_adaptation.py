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

    def test_boolean_pnl_and_partition_type_rejected(self):
        with self.assertRaises(ValueError):
            TradeObservation("bool-pnl", "s", "risk_on", self.now, True, "src")
        with self.assertRaises(ValueError):
            TradeObservation("bad-partition", "s", "risk_on", self.now, 1.0, "src", None)

    def test_strategy_evidence_is_append_only(self):
        self.add("e1", 10)
        with self.assertRaises(Exception):
            self.store._db.execute(
                "UPDATE strategy_observations SET net_pnl=999 WHERE event_id='e1'"
            )
        with self.assertRaises(Exception):
            self.store._db.execute(
                "DELETE FROM strategy_observations WHERE event_id='e1'"
            )
        self.assertEqual(self.store.performance("s1", "risk_on", "train").net_pnl, 10)

    def test_weight_proposal_rejects_boolean_and_invalid_sample_thresholds(self):
        for kwargs in (
            {"current_weight": True},
            {"max_step": True},
            {"min_train": True},
            {"min_test": 0},
            {"min_train": 1.5},
        ):
            with self.subTest(kwargs=kwargs):
                values = {"current_weight": 0.5}
                values.update(kwargs)
                with self.assertRaises(ValueError):
                    propose_regime_weight(self.store, "s1", "risk_on", **values)


if __name__ == "__main__": unittest.main()

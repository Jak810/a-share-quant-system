"""Strict validation tests for research-only strategy scorecards."""
import unittest

from qiyun.strategy_metrics import StrategyScorecard, propose_weight


class StrategyMetricsHardeningTests(unittest.TestCase):
    def scorecard(self, **changes):
        values = dict(
            strategy_id="alpha-1", trades=40, wins=25,
            gross_profit=240.0, gross_loss=100.0, net_pnl=120.0,
            max_drawdown=0.08,
        )
        values.update(changes)
        return StrategyScorecard(**values)

    def test_scorecard_rejects_boolean_trade_counts(self):
        for field in ("trades", "wins"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.scorecard(**{field: True})

    def test_scorecard_rejects_boolean_or_nonfinite_metrics(self):
        for field, value in (
            ("gross_profit", True), ("gross_loss", float("nan")),
            ("net_pnl", float("inf")), ("max_drawdown", False),
        ):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.scorecard(**{field: value})

    def test_scorecard_rejects_invalid_drawdown_and_negative_gross_values(self):
        for field, value in (("max_drawdown", 1.01), ("gross_profit", -1), ("gross_loss", -1)):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.scorecard(**{field: value})

    def test_scorecard_rejects_control_characters_in_strategy_identity(self):
        with self.assertRaisesRegex(ValueError, "规范"):
            self.scorecard(strategy_id="alpha\n1")

    def test_scorecard_rejects_padded_strategy_identity(self):
        with self.assertRaisesRegex(ValueError, "规范"):
            self.scorecard(strategy_id=" alpha-1 ")

    def test_profit_factor_overflow_is_not_treated_as_infinite_evidence(self):
        item = self.scorecard(gross_profit=1e308, gross_loss=1e-308)
        self.assertIsNone(item.profit_factor)
        self.assertEqual(propose_weight(item, 0.5).proposed_weight, 0.5)

    def test_zero_loss_sample_has_undefined_profit_factor_and_no_weight_increase(self):
        item = self.scorecard(gross_profit=240.0, gross_loss=0.0, net_pnl=240.0)
        self.assertIsNone(item.profit_factor)
        proposal = propose_weight(item, 0.5)
        self.assertEqual(proposal.proposed_weight, 0.5)

    def test_valid_scorecard_can_only_propose_bounded_research_change(self):
        proposal = propose_weight(self.scorecard(), 0.5)
        self.assertAlmostEqual(proposal.proposed_weight, 0.55)
        self.assertIn("人工审批", proposal.reason)
        self.assertEqual(proposal.status, "research_only_pending_validation_and_human_approval")

    def test_weight_proposal_rejects_boolean_and_nonfinite_inputs(self):
        item = self.scorecard()
        for kwargs in (
            {"current_weight": True},
            {"max_step": float("nan")},
            {"max_step": float("inf")},
            {"min_trades": True},
            {"min_trades": 0},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                propose_weight(item, kwargs.pop("current_weight", 0.5), **kwargs)

    def test_weight_proposal_rejects_non_scorecard(self):
        with self.assertRaises(TypeError):
            propose_weight(object(), 0.5)


if __name__ == "__main__":
    unittest.main()

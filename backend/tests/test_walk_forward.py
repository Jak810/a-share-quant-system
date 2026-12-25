import unittest
from datetime import datetime, timedelta, timezone

from qiyun.walk_forward import make_windows, evaluate_walk_forward


class WalkForwardTests(unittest.TestCase):
    def test_embargo_windows_are_disjoint(self):
        windows = make_windows(40, 12, 5, 5, step=5, embargo=2)
        self.assertEqual(windows[0].validation_start, 14)
        self.assertEqual(windows[0].test_start, 21)
        self.assertLess(windows[0].train_end, windows[0].validation_start)
        self.assertLess(windows[0].validation_end, windows[0].test_start)

    def test_window_sizes_reject_booleans(self):
        with self.assertRaises(ValueError):
            make_windows(True, 5, 3, 3)
        with self.assertRaises(ValueError):
            make_windows(30, 5, 3, 3, step=True)
        with self.assertRaises(ValueError):
            make_windows(30, 5, 3, 3, embargo=True)

    def test_evaluator_rejects_boolean_and_non_numeric_inputs(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(20)]
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [True] + [0.01]*19, [0.1]*20, 8, 4, 4)
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [False] + [0.1]*19, 8, 4, 4)
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [0.1]*20, 8, 4, 4, cost_scenarios_bps=(0, True))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [0.1]*20, 8, 4, 4, max_test_drawdown=True)
        with self.assertRaises(ValueError):
            evaluate_walk_forward([None]*20, [0.01]*20, [0.1]*20, 8, 4, 4)

    def test_insufficient_data_rejected(self):
        with self.assertRaises(ValueError):
            make_windows(10, 5, 3, 3, embargo=1)

    def test_evaluation_cost_stress(self):
        n = 40
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(n)]
        returns = [0.002] * n
        turnover = [1.0] * n
        result = evaluate_walk_forward(ts, returns, turnover, 12, 5, 5,
                                       cost_scenarios_bps=(0, 10, 30), step=5, embargo=1)
        self.assertTrue(result)
        self.assertEqual(result[0].cost_stress[0].cost_bps, 0)
        self.assertGreater(result[0].cost_stress[0].test.total_return,
                           result[0].cost_stress[-1].test.total_return)

    def test_duplicate_timestamp_rejected(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc)] * 20
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [0.1]*20, 8, 4, 4)

    def test_naive_timestamp_rejected(self):
        ts = [datetime(2025, 1, 1) + timedelta(days=i) for i in range(20)]
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [0.1]*20, 8, 4, 4)

    def test_bad_turnover_rejected(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(20)]
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [-0.1]*20, 8, 4, 4)

    def test_returns_compounded_and_drawdown(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(20)]
        returns = [0.1, -0.2] * 10
        result = evaluate_walk_forward(ts, returns, [0]*20, 8, 4, 4)
        self.assertGreaterEqual(result[0].test.max_drawdown, 0)

    def test_failed_stress_does_not_pass(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(20)]
        returns = [0.0001] * 20
        result = evaluate_walk_forward(ts, returns, [1]*20, 8, 4, 4,
                                       cost_scenarios_bps=(0, 10))
        self.assertEqual(result[0].status, "research_failed_cost_or_risk_stress")

    def test_negative_validation_cannot_pass_on_positive_test_alone(self):
        n = 20
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(n)]
        returns = [0.001] * 8 + [-0.01] * 4 + [0.02] * 4 + [0.001] * 4
        result = evaluate_walk_forward(
            ts, returns, [0.0] * n, 8, 4, 4,
            cost_scenarios_bps=(0,), step=4, embargo=0,
        )
        stress = result[0].cost_stress[0]
        self.assertFalse(stress.validation_passed)
        self.assertTrue(stress.test_passed)
        self.assertEqual(result[0].status, "research_failed_cost_or_risk_stress")

    def test_train_overfit_gap_uses_same_base_cost_as_test(self):
        n = 20
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(n)]
        returns = [0.01] * n
        turnover = [1.0] * n
        result = evaluate_walk_forward(
            ts, returns, turnover, 8, 4, 4,
            cost_scenarios_bps=(10,), step=4, embargo=0,
        )
        expected_train = (1 + 0.01 - 10 / 10000) ** 8 - 1
        self.assertAlmostEqual(result[0].train.total_return, expected_train)

    def test_cost_scenarios_validation(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(20)]
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [0.01]*20, [0.1]*20, 8, 4, 4, cost_scenarios_bps=())


if __name__ == '__main__':
    unittest.main()

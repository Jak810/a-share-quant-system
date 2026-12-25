import unittest
from datetime import date, timedelta

from qiyun.performance import evaluate_daily_performance


class DailyPerformanceTests(unittest.TestCase):
    def test_compounds_equity_and_compares_aligned_benchmark(self):
        dates = [date(2025, 1, 1) + timedelta(days=i) for i in range(4)]
        result = evaluate_daily_performance(
            dates, [101.0, 100.0, 103.0, 105.0], initial_equity=100.0,
            benchmark_returns=[0.005, -0.005, 0.01, 0.005],
        )
        self.assertAlmostEqual(result.total_return, 0.05)
        self.assertAlmostEqual(result.max_drawdown, 1 / 101)
        self.assertIsNotNone(result.benchmark_return)
        self.assertIsNotNone(result.excess_return)
        self.assertEqual(result.observations, 4)

    def test_rejects_misaligned_or_unsorted_dates(self):
        dates = [date(2025, 1, 1), date(2025, 1, 2)]
        with self.assertRaises(ValueError):
            evaluate_daily_performance(dates, [101.0, 102.0], initial_equity=100.0,
                                       benchmark_returns=[0.01])
        with self.assertRaises(ValueError):
            evaluate_daily_performance(dates[::-1], [101.0, 102.0], initial_equity=100.0)

    def test_rejects_boolean_nonfinite_and_nonpositive_equity(self):
        dates = [date(2025, 1, 1)]
        for value in (True, float("nan"), 0.0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluate_daily_performance(dates, [value], initial_equity=100.0)

    def test_constant_returns_have_undefined_sharpe_and_calmar_without_drawdown(self):
        dates = [date(2025, 1, 1) + timedelta(days=i) for i in range(3)]
        result = evaluate_daily_performance(dates, [101.0, 102.01, 103.0301],
                                            initial_equity=100.0)
        self.assertIsNone(result.sharpe)
        self.assertIsNone(result.calmar)
        self.assertEqual(result.max_drawdown, 0.0)


if __name__ == "__main__":
    unittest.main()

import math
import unittest

from qiyun.multiple_testing import probability_of_backtest_overfitting


class ProbabilityOfBacktestOverfittingTests(unittest.TestCase):
    def _matrix(self, count=4, periods=16):
        return [
            [((i + 1) * (j + 2) % 11 - 5) / 100 + (i * j % 3) / 1000
             for j in range(periods)]
            for i in range(count)
        ]

    def test_cscv_split_count_and_bounds(self):
        result = probability_of_backtest_overfitting(self._matrix(), partitions=4)
        self.assertEqual(result.split_count, math.comb(4, 2))
        self.assertEqual(result.candidate_count, 4)
        self.assertEqual(result.observation_count, 16)
        self.assertGreaterEqual(result.probability_of_backtest_overfitting, 0.0)
        self.assertLessEqual(result.probability_of_backtest_overfitting, 1.0)
        self.assertGreaterEqual(result.median_oos_rank_fraction, 0.0)
        self.assertLessEqual(result.median_oos_rank_fraction, 1.0)

    def test_rejects_odd_or_boolean_partition_count(self):
        for value in (True, 3, 5, 4.0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                probability_of_backtest_overfitting(self._matrix(), partitions=value)

    def test_rejects_too_few_candidates(self):
        with self.assertRaisesRegex(ValueError, "至少需要4个"):
            probability_of_backtest_overfitting(self._matrix(count=3), partitions=4)

    def test_rejects_unequal_rows(self):
        rows = self._matrix()
        rows[-1] = rows[-1][:-1]
        with self.assertRaisesRegex(ValueError, "长度必须一致"):
            probability_of_backtest_overfitting(rows, partitions=4)

    def test_rejects_non_divisible_observations(self):
        with self.assertRaisesRegex(ValueError, "可被partitions整除"):
            probability_of_backtest_overfitting(self._matrix(periods=15), partitions=4)

    def test_rejects_boolean_non_numeric_and_non_finite_returns(self):
        for bad in (True, "0.1", float("nan"), float("inf"), -float("inf")):
            rows = self._matrix()
            rows[0][0] = bad
            with self.subTest(value=bad), self.assertRaises(ValueError):
                probability_of_backtest_overfitting(rows, partitions=4)

    def test_rejects_zero_variance_partition(self):
        rows = [[0.01] * 16 for _ in range(4)]
        with self.assertRaisesRegex(ValueError, "方差必须大于零"):
            probability_of_backtest_overfitting(rows, partitions=4)

    def test_rejects_excessive_split_combinations(self):
        rows = self._matrix(periods=18)
        with self.assertRaisesRegex(ValueError, "组合过多"):
            probability_of_backtest_overfitting(rows, partitions=18)

    def test_rejects_excessive_candidate_workload(self):
        rows = self._matrix(count=100, periods=1000)
        with self.assertRaisesRegex(ValueError, "工作量上限"):
            probability_of_backtest_overfitting(rows, partitions=8)

    def test_rejects_overflowing_return_statistics(self):
        rows = [[1e308, -1e308] * 4 for _ in range(4)]
        with self.assertRaises(ValueError):
            probability_of_backtest_overfitting(rows, partitions=4)

    def test_is_deterministic(self):
        rows = self._matrix()
        self.assertEqual(
            probability_of_backtest_overfitting(rows, partitions=4),
            probability_of_backtest_overfitting(rows, partitions=4),
        )


if __name__ == "__main__":
    unittest.main()

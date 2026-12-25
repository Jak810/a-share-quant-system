import math
import unittest
from unittest.mock import patch

from qiyun.multiple_testing import (_winner_oos_rank_fraction, probability_of_backtest_overfitting,
                                    adjust_p_values, ResearchFamilyCandidate,
                                    ResearchFamilyManifest, rank_research_family)


class MultipleTestingCorrectionTests(unittest.TestCase):
    def test_bonferroni_controls_familywise_error(self):
        result = adjust_p_values({"a": 0.01, "b": 0.03, "c": 0.20},
                                 method="bonferroni", alpha=0.05)
        values = {item.hypothesis: item for item in result.hypotheses}
        self.assertEqual(result.family_size, 3)
        self.assertAlmostEqual(values["a"].adjusted_p_value, 0.03)
        self.assertAlmostEqual(values["b"].adjusted_p_value, 0.09)
        self.assertTrue(values["a"].significant)
        self.assertFalse(values["b"].significant)

    def test_benjamini_hochberg_is_monotone_and_order_independent(self):
        first = adjust_p_values({"c": 0.04, "a": 0.01, "b": 0.03})
        second = adjust_p_values({"b": 0.03, "c": 0.04, "a": 0.01})
        self.assertEqual(first, second)
        values = {item.hypothesis: item.adjusted_p_value for item in first.hypotheses}
        self.assertAlmostEqual(values["a"], 0.03)
        self.assertAlmostEqual(values["b"], 0.04)
        self.assertAlmostEqual(values["c"], 0.04)
        ordered = [item.adjusted_p_value for item in first.hypotheses]
        self.assertEqual(ordered, sorted(ordered))

    def test_correction_rejects_incomplete_or_invalid_inputs(self):
        for bad in ({}, {"a": True}, {"a": float("nan")}, {"a": 1.1}, {"": 0.1}):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                adjust_p_values(bad)
        with self.assertRaises(ValueError):
            adjust_p_values({"a": 0.1}, method="holm")
        with self.assertRaises(ValueError):
            adjust_p_values({"a": 0.1}, alpha=True)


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
        rows = self._matrix(count=200, periods=1000)
        with self.assertRaisesRegex(ValueError, "工作量上限"):
            probability_of_backtest_overfitting(rows, partitions=8)

    def test_rejects_overflowing_return_statistics(self):
        rows = [[1e308, -1e308] * 4 for _ in range(4)]
        with self.assertRaises(ValueError):
            probability_of_backtest_overfitting(rows, partitions=4)

    def test_tied_in_sample_winners_average_oos_ranks_without_order_bias(self):
        # Candidates 0 and 1 tie in-sample but rank worst and best OOS.
        # Their combined contribution must be the average rank, independent
        # of which tied candidate appears first.
        self.assertEqual(_winner_oos_rank_fraction([2.0, 2.0, 1.0, 0.0],
                                                   [0.0, 3.0, 1.0, 2.0]), 0.5)
        self.assertEqual(_winner_oos_rank_fraction([2.0, 2.0, 1.0, 0.0],
                                                   [3.0, 0.0, 1.0, 2.0]), 0.5)

    def test_relative_oos_rank_uses_n_plus_one_normalization(self):
        # With four candidates, best and worst ranks are 1/5 and 4/5,
        # not 1/4 and 4/4. The normalized rank stays strictly inside (0, 1).
        self.assertEqual(_winner_oos_rank_fraction([4.0, 3.0, 2.0, 1.0],
                                                   [4.0, 3.0, 2.0, 1.0]), 0.8)
        self.assertEqual(_winner_oos_rank_fraction([4.0, 3.0, 2.0, 1.0],
                                                   [1.0, 2.0, 3.0, 4.0]), 0.2)

    def test_rejects_mean_overflow_as_value_error(self):
        rows = [[1e308] * 16 for _ in range(4)]
        with self.assertRaisesRegex(ValueError, "均值统计溢出"):
            probability_of_backtest_overfitting(rows, partitions=4)

    def test_exact_median_oos_rank_is_not_counted_as_overfitting(self):
        # PBO is P(omega < 0.5), not P(omega <= 0.5). A median-rank tie
        # must therefore contribute zero to the overfitting count.
        with patch("qiyun.multiple_testing._winner_oos_rank_fraction", return_value=0.5):
            result = probability_of_backtest_overfitting(self._matrix(), partitions=4)
        self.assertEqual(result.below_median_count, 0)
        self.assertEqual(result.probability_of_backtest_overfitting, 0.0)
        self.assertEqual(result.median_oos_rank_fraction, 0.5)

    def test_is_deterministic(self):
        rows = self._matrix()
        self.assertEqual(
            probability_of_backtest_overfitting(rows, partitions=4),
            probability_of_backtest_overfitting(rows, partitions=4),
        )


class CompleteResearchFamilyRankingTests(unittest.TestCase):
    def _manifest(self):
        rows = []
        for i in range(4):
            returns = tuple(
                ((i + 1) * (j + 2) % 11 - 5) / 100 + (i * j % 3) / 1000
                for j in range(16)
            )
            rows.append(ResearchFamilyCandidate(
                f"candidate-{i}", returns, (i + 1) / 100,
            ))
        return ResearchFamilyManifest("family-2026-01", tuple(rows), partitions=4)

    def _metrics(self, manifest):
        return {
            item.candidate_id: (0.10 - index * 0.01, 0.05 + index * 0.01)
            for index, item in enumerate(manifest.candidates)
        }

    def test_complete_family_digest_and_correction_feed_ranking(self):
        manifest = self._manifest()
        result = rank_research_family(
            manifest, self._metrics(manifest),
            expected_manifest_sha256=manifest.sha256(),
        )
        self.assertEqual(result.correction.family_size, 4)
        self.assertEqual(result.pbo.candidate_count, 4)
        self.assertEqual([item.rank for item in result.candidates], [1, 2, 3, 4])
        self.assertEqual(result.manifest_sha256, manifest.sha256())
        self.assertTrue(all(item.adjusted_p_value >= item.raw_p_value
                            for item in result.candidates))

    def test_manifest_digest_mismatch_fails_closed(self):
        manifest = self._manifest()
        with self.assertRaisesRegex(ValueError, "摘要不匹配"):
            rank_research_family(
                manifest, self._metrics(manifest),
                expected_manifest_sha256="0" * 64,
            )

    def test_missing_or_extra_validation_candidate_fails_closed(self):
        manifest = self._manifest()
        metrics = self._metrics(manifest)
        with self.assertRaisesRegex(ValueError, "完全一致"):
            rank_research_family(
                manifest, {key: value for key, value in metrics.items()
                           if key != "candidate-3"},
                expected_manifest_sha256=manifest.sha256(),
            )
        with self.assertRaisesRegex(ValueError, "完全一致"):
            rank_research_family(
                manifest, {**metrics, "unregistered": (0.1, 0.1)},
                expected_manifest_sha256=manifest.sha256(),
            )

    def test_duplicate_trial_ids_fail_closed(self):
        manifest = self._manifest()
        duplicate = ResearchFamilyManifest(
            manifest.family_id,
            manifest.candidates + (manifest.candidates[0],),
            partitions=4,
        )
        metrics = {**self._metrics(manifest), "unused": (0.0, 0.0)}
        with self.assertRaisesRegex(ValueError, "重复候选ID"):
            rank_research_family(
                duplicate, metrics,
                expected_manifest_sha256=duplicate.sha256(),
            )

    def test_failed_and_abandoned_trials_remain_in_correction_family(self):
        manifest = self._manifest()
        expanded = ResearchFamilyManifest(
            manifest.family_id,
            manifest.candidates + (
                ResearchFamilyCandidate("failed-run-1", (), None, "failed"),
                ResearchFamilyCandidate("abandoned-run-2", (), None, "abandoned"),
            ),
            partitions=4,
        )
        result = rank_research_family(
            expanded, self._metrics(manifest),
            expected_manifest_sha256=expanded.sha256(),
        )
        self.assertEqual(result.correction.family_size, 6)
        self.assertEqual(result.pbo.candidate_count, 4)
        corrected = {item.hypothesis: item.adjusted_p_value
                     for item in result.correction.hypotheses}
        self.assertEqual(corrected["failed-run-1"], 1.0)
        self.assertEqual(corrected["abandoned-run-2"], 1.0)

    def test_missing_p_value_fails_closed(self):
        manifest = self._manifest()
        incomplete = ResearchFamilyManifest(
            manifest.family_id,
            tuple(ResearchFamilyCandidate(item.candidate_id, item.returns, float("nan"))
                  if item.candidate_id == "candidate-2" else item
                  for item in manifest.candidates),
            partitions=4,
        )
        with self.assertRaisesRegex(ValueError, "p值"):
            rank_research_family(
                incomplete, self._metrics(incomplete),
                expected_manifest_sha256=incomplete.sha256(),
            )

    def test_pbo_gate_blocks_all_candidates_when_family_overfits(self):
        # Use the normal deterministic family but force a strict threshold.
        manifest = self._manifest()
        result = rank_research_family(
            manifest, self._metrics(manifest),
            expected_manifest_sha256=manifest.sha256(),
            max_pbo=0.0,
        )
        if result.pbo.probability_of_backtest_overfitting > 0:
            self.assertEqual(result.admitted_for_further_review, ())


if __name__ == "__main__":
    unittest.main()

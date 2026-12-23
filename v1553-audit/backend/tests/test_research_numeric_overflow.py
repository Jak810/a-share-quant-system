"""Overflow and type-boundary regression tests for research metrics."""
import unittest
from datetime import datetime, timedelta, timezone

from qiyun.data_quality import DatasetQualityEvidence
from qiyun.research_governance import ResearchCandidate, benjamini_hochberg
from qiyun.walk_forward import evaluate_walk_forward

H1, H2 = "a" * 64, "b" * 64


class ResearchNumericOverflowTests(unittest.TestCase):
    def test_dataset_quality_rejects_huge_ratio_without_leaking_overflow_error(self):
        for field in ("security_coverage_ratio", "max_missing_ratio", "min_security_coverage_ratio"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                DatasetQualityEvidence(
                    dataset_sha256=H1, observation_count=10, duplicate_observation_count=0,
                    missing_observation_count=0, invalid_price_volume_count=0,
                    timestamp_regression_count=0, future_available_at_count=0,
                    security_coverage_ratio=10 ** 1000 if field == "security_coverage_ratio" else 1.0,
                    max_missing_ratio=10 ** 1000 if field == "max_missing_ratio" else 0.01,
                    min_security_coverage_ratio=10 ** 1000 if field == "min_security_coverage_ratio" else 0.98,
                    source_lineage_verified=True, corporate_actions_point_in_time=True,
                    trading_calendar_verified=True,
                )

    def test_candidate_probability_and_metric_overflow_rejected_as_value_error(self):
        base = dict(
            candidate_id="alpha", version="1.0", artifact_sha256=H1, evidence_sha256=H2,
            p_value=0.01, oos_sharpe=1.0, max_drawdown=0.1, observations=100,
            pbo=0.1, point_in_time=True, survivorship_free=True, includes_delisted=True,
            nested_walk_forward_passed=True, embargo_passed=True, cost_stress_passed=True,
        )
        for field, value in (("p_value", 10 ** 1000), ("pbo", 10 ** 1000),
                             ("oos_sharpe", 10 ** 1000), ("max_drawdown", 10 ** 1000)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                ResearchCandidate(**{**base, field: value})

    def test_walk_forward_rejects_huge_inputs_and_compounding_overflow(self):
        ts = [datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(days=i) for i in range(20)]
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [10 ** 1000] + [0.01] * 19, [0.1] * 20, 8, 4, 4)
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [1e308] * 20, [0.1] * 20, 8, 4, 4)
        with self.assertRaises(ValueError):
            evaluate_walk_forward(ts, [1e308, -0.5] + [0.0] * 18, [0.1] * 20, 8, 4, 4)

    def test_bh_rejects_huge_probability_as_value_error(self):
        with self.assertRaises(ValueError):
            benjamini_hochberg([10 ** 1000])


if __name__ == "__main__":
    unittest.main()

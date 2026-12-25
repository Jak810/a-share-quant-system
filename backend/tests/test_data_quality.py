import unittest
from datetime import date, datetime, timezone
from qiyun.data_ingest import OHLCVBar
from qiyun.data_quality import audit_market_bars

from qiyun.data_quality import DatasetQualityEvidence

H = "a" * 64


def evidence(**changes):
    values = dict(
        dataset_sha256=H, observation_count=1000, duplicate_observation_count=0,
        missing_observation_count=2, invalid_price_volume_count=0,
        timestamp_regression_count=0, future_available_at_count=0,
        security_coverage_ratio=0.995, source_lineage_verified=True,
        corporate_actions_point_in_time=True, trading_calendar_verified=True,
    )
    values.update(changes)
    return DatasetQualityEvidence(**values)


class DatasetQualityEvidenceTests(unittest.TestCase):
    def test_clean_dataset_passes_with_pit_and_lineage_evidence(self):
        result = evidence()
        self.assertTrue(result.eligible)
        self.assertEqual(result.blockers, ())

    def test_detects_duplicates_missing_values_future_information_and_bad_lineage(self):
        result = evidence(
            duplicate_observation_count=1, missing_observation_count=100,
            future_available_at_count=1, source_lineage_verified=False,
            corporate_actions_point_in_time=False, trading_calendar_verified=False,
        )
        self.assertFalse(result.eligible)
        self.assertIn("DUPLICATE_OBSERVATIONS", result.blockers)
        self.assertIn("MISSING_DATA_THRESHOLD", result.blockers)
        self.assertIn("FUTURE_INFORMATION_LEAKAGE", result.blockers)
        self.assertIn("SOURCE_LINEAGE_UNVERIFIED", result.blockers)
        self.assertIn("CORPORATE_ACTIONS_NOT_POINT_IN_TIME", result.blockers)
        self.assertIn("TRADING_CALENDAR_UNVERIFIED", result.blockers)

    def test_rejects_invalid_counts_and_boolean_counts(self):
        for changes in ({"observation_count": 0}, {"duplicate_observation_count": True},
                        {"future_available_at_count": -1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                evidence(**changes)

    def test_rejects_quality_counts_that_exceed_dataset_size(self):
        for changes in (
            {"duplicate_observation_count": 1001},
            {"missing_observation_count": 1001},
            {"invalid_price_volume_count": 1001},
            {"future_available_at_count": 1001},
            {"timestamp_regression_count": 1000},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                evidence(**changes)

    def test_allows_maximum_possible_timestamp_regressions(self):
        result = evidence(observation_count=3, missing_observation_count=0,
                          timestamp_regression_count=2)
        self.assertIn("TIMESTAMP_ORDER_INVALID", result.blockers)

    def test_rejects_bad_hash_ratio_and_non_boolean_attestations(self):
        for changes in ({"dataset_sha256": "bad"}, {"security_coverage_ratio": 1.1},
                        {"source_lineage_verified": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                evidence(**changes)


if __name__ == "__main__":
    unittest.main()

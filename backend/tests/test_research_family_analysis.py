from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from qiyun.algorithm_research import AlgorithmResearchRegistry
from qiyun.experiment_registry import AppendOnlyExperimentRegistry
from qiyun.research_experiment_pipeline import ResearchExperimentRecorder
from qiyun.research_family_analysis import analyze_sealed_research_family, analyze_recorded_research_family


NOW = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)
H = "a" * 64
B = "b" * 64


class SealedResearchFamilyAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.algorithm = AlgorithmResearchRegistry(root / "algorithm.sqlite3")
        self.inventory = AppendOnlyExperimentRegistry(root / "inventory.sqlite3")
        self.recorder = ResearchExperimentRecorder(self.algorithm, self.inventory)
        self.algorithm.register(
            candidate_id="candidate", name="test family", family="sma",
            source_uri="https://example.org/source", source_license="MIT",
            discovered_by="test", discovered_at=NOW - timedelta(days=2),
        )
        self.algorithm.record_implementation(
            "candidate", code_sha256=H, implementer_id="test",
            implemented_at=NOW - timedelta(days=1),
        )
        for index in range(4):
            started = NOW + timedelta(minutes=index * 2)
            self.recorder.record_completed(
                "candidate", family_id="sma", experiment_id=f"trial-{index}",
                dataset_sha256=B, dataset_cutoff=NOW - timedelta(days=3),
                config_sha256=f"{index + 1:064x}",
                result={
                    "candidate_id": "candidate", "outcome": "SUCCEEDED",
                    "validation": {
                        "observation_dates": [
                            (date(2025, 1, 1) + timedelta(days=j)).isoformat()
                            for j in range(8)
                        ],
                        "daily_returns": [
                            (index + 1) * (j - 3.5) * 0.001
                            for j in range(8)
                        ],
                    },
                },
                outcome="SUCCEEDED", artifact_sha256=H, created_by="test",
                started_at=started, finished_at=started + timedelta(minutes=1),
                allow_unstarted_legacy=True,
            )
        self.dates = tuple(date(2025, 1, 1) + timedelta(days=i) for i in range(8))
        # Each CSCV half-sample contains distinct values, so every Sharpe
        # calculation has nonzero variance.
        self.returns = {
            f"trial-{i}": tuple((i + 1) * (j - 3.5) * 0.001 for j in range(8))
            for i in range(4)
        }
        self.p_values = {f"trial-{i}": 0.01 * (i + 1) for i in range(4)}

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_sealed_parity_checked_family_and_computes_analysis(self):
        with self.assertRaisesRegex(PermissionError, "尚未封存"):
            analyze_sealed_research_family(
                self.recorder, family_id="sma", p_values=self.p_values,
                candidate_returns=self.returns, observation_dates=self.dates,
            )
        self.inventory.seal("sma", now=NOW + timedelta(hours=1))
        result = analyze_sealed_research_family(
            self.recorder, family_id="sma", p_values=self.p_values,
            candidate_returns=self.returns, observation_dates=self.dates,
        )
        self.assertEqual(result.experiment_count, 4)
        self.assertEqual(result.successful_experiment_ids, tuple(sorted(self.p_values)))
        self.assertEqual(result.correction.family_size, 4)
        self.assertEqual(result.correction.method, "benjamini_hochberg")
        self.assertEqual(result.pbo.candidate_count, 4)
        self.assertEqual(result.pbo.observation_count, 8)
        self.assertEqual(result.observation_start, self.dates[0])
        self.assertEqual(result.observation_end, self.dates[-1])

    def test_reads_validation_returns_directly_from_sealed_experiment_records(self):
        self.inventory.seal("sma", now=NOW + timedelta(hours=1))
        result = analyze_recorded_research_family(
            self.recorder, family_id="sma", p_values=self.p_values,
        )
        self.assertEqual(result.successful_experiment_ids, tuple(sorted(self.p_values)))
        self.assertEqual(result.pbo.candidate_count, 4)
        self.assertEqual(result.pbo.observation_count, 8)
        self.assertEqual(result.observation_start, self.dates[0])
        self.assertEqual(result.observation_end, self.dates[-1])

    def test_rejects_incomplete_pvalue_or_return_family(self):
        self.inventory.seal("sma", now=NOW + timedelta(hours=1))
        with self.assertRaisesRegex(ValueError, "p_values必须"):
            analyze_sealed_research_family(
                self.recorder, family_id="sma", p_values={"trial-0": 0.01},
                candidate_returns=self.returns, observation_dates=self.dates,
            )
        with self.assertRaisesRegex(ValueError, "candidate_returns必须"):
            analyze_sealed_research_family(
                self.recorder, family_id="sma", p_values=self.p_values,
                candidate_returns={"trial-0": self.returns["trial-0"]},
                observation_dates=self.dates,
            )

    def test_rejects_unaligned_or_nonchronological_return_dates(self):
        self.inventory.seal("sma", now=NOW + timedelta(hours=1))
        with self.assertRaisesRegex(ValueError, "严格递增"):
            analyze_sealed_research_family(
                self.recorder, family_id="sma", p_values=self.p_values,
                candidate_returns=self.returns,
                observation_dates=(self.dates[0], self.dates[0], *self.dates[2:]),
            )
        short = dict(self.returns)
        short["trial-0"] = (0.01,) * 7
        with self.assertRaisesRegex(ValueError, "一一对齐"):
            analyze_sealed_research_family(
                self.recorder, family_id="sma", p_values=self.p_values,
                candidate_returns=short, observation_dates=self.dates,
            )


if __name__ == "__main__":
    unittest.main()

"""Input and runner-metric hardening for global research orchestration."""
from datetime import datetime, timezone, timedelta
import math
from pathlib import Path
import tempfile
import unittest

from qiyun.global_research import (
    AlgorithmDiscovery, DatasetManifest, GlobalAlgorithmDiscoveryInbox,
    ResearchExperimentQueue,
)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
DIGEST = "a" * 64


class GlobalResearchInputHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "research.sqlite3"
        self.queue = ResearchExperimentQueue(self.db, require_experiment_recorder=False)
        self.dataset = DatasetManifest(
            dataset_id="cn-a-share-daily",
            content_sha256=DIGEST,
            cutoff=NOW - timedelta(days=1),
            license_id="licensed-internal",
            point_in_time=True,
            survivorship_free=True,
            includes_delisted=True,
            timezone_name="Asia/Shanghai",
            frequency="daily",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_timeout_rejects_bool_nonfinite_nonpositive_and_non_numeric(self):
        bad_values = (True, False, float("nan"), float("inf"), -float("inf"), 0, -1, "10")
        for value in bad_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "有限正数"):
                    ResearchExperimentQueue(self.db, timeout=value)
                with self.assertRaisesRegex(ValueError, "有限正数"):
                    GlobalAlgorithmDiscoveryInbox(self.db, timeout=value)

    def test_queue_rejects_control_characters_in_job_identity(self):
        with self.assertRaisesRegex(ValueError, "控制字符"):
            self.queue.enqueue(
                job_id="job\nforged",
                candidate_id="candidate-1",
                dataset=self.dataset,
                config={"window": 20},
                seed=1,
                created_at=NOW,
            )

    def test_discovery_rejects_control_characters_in_discovery_metadata(self):
        with self.assertRaisesRegex(ValueError, "控制字符"):
            AlgorithmDiscovery(
                title="Momentum\nstrategy",
                family="momentum",
                source_uri="https://example.org/paper",
                source_kind="PAPER",
                license_id="MIT",
                discovered_at=NOW,
                abstract_sha256=DIGEST,
                discovered_by="crawler",
            )

    def test_discovery_rejects_noncanonical_tags(self):
        for tags in ((" valid",), ("line\nbreak",), ("x" * 65,), (1,)):
            with self.subTest(tags=tags):
                with self.assertRaisesRegex(ValueError, "规范化"):
                    AlgorithmDiscovery(
                        title="Momentum strategy",
                        family="momentum",
                        source_uri="https://example.org/paper",
                        source_kind="PAPER",
                        license_id="MIT",
                        discovered_at=NOW,
                        abstract_sha256=DIGEST,
                        discovered_by="crawler",
                        tags=tags,
                    )

    def test_runner_cannot_claim_more_folds_than_observations(self):
        self.queue.enqueue(
            job_id="impossible-folds",
            candidate_id="candidate-1",
            dataset=self.dataset,
            config={"window": 20},
            seed=7,
            created_at=NOW,
        )

        def runner(**kwargs):
            import hashlib
            return {
                "dataset_sha256": kwargs["dataset"].content_sha256,
                "config_sha256": hashlib.sha256(b'{"window":20}').hexdigest(),
                "dataset_cutoff": kwargs["dataset"].cutoff.isoformat(),
                "seed": kwargs["seed"],
                "metrics": {
                    "observations": 2,
                    "fold_count": 3,
                    "oos_sharpe": 0.2,
                    "max_drawdown": 0.1,
                    "total_return": 0.05,
                    "turnover": 0.2,
                    "cost_bps": 5.0,
                },
            }

        result = self.queue.run_one(worker_id="worker-1", runner=runner, now=NOW)
        self.assertEqual(result.status, "FAILED")
        self.assertEqual(result.error_code, "ValueError")
        self.assertIsNone(result.result)

    def test_valid_runner_fold_count_at_observation_boundary_passes(self):
        self.queue.enqueue(
            job_id="valid-fold-boundary",
            candidate_id="candidate-1",
            dataset=self.dataset,
            config={"window": 20},
            seed=8,
            created_at=NOW,
        )

        def runner(**kwargs):
            import hashlib
            return {
                "dataset_sha256": kwargs["dataset"].content_sha256,
                "config_sha256": hashlib.sha256(b'{"window":20}').hexdigest(),
                "dataset_cutoff": kwargs["dataset"].cutoff.isoformat(),
                "seed": kwargs["seed"],
                "metrics": {
                    "observations": 3,
                    "fold_count": 3,
                    "oos_sharpe": 0.2,
                    "max_drawdown": 0.1,
                    "total_return": 0.05,
                    "turnover": 0.2,
                    "cost_bps": 5.0,
                },
            }

        result = self.queue.run_one(worker_id="worker-1", runner=runner, now=NOW)
        self.assertEqual(result.status, "SUCCEEDED")


if __name__ == "__main__":
    unittest.main()

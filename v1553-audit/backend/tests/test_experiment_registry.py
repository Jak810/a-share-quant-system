from datetime import datetime, timedelta, timezone
from pathlib import Path
import math
import sqlite3
import tempfile
import unittest

from qiyun.experiment_registry import AppendOnlyExperimentRegistry, ExperimentInventoryEntry

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
H = "a" * 64


def entry(experiment_id="trial-1", **changes):
    values = dict(family_id="family-a", experiment_id=experiment_id, outcome="FAILED",
                  configuration_sha256=H, artifact_sha256="b" * 64,
                  evidence_sha256="c" * 64, started_at=NOW,
                  finished_at=NOW + timedelta(seconds=1))
    values.update(changes)
    return ExperimentInventoryEntry(**values)


class AppendOnlyExperimentRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "experiments.sqlite3"
        self.registry = AppendOnlyExperimentRegistry(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_records_failed_trials_and_seals_deterministic_inventory(self):
        self.registry.register(entry("trial-b", outcome="ABANDONED"))
        self.registry.register(entry("trial-a", outcome="FAILED"))
        first = self.registry.seal("family-a", now=NOW, minimum_experiments=2)
        self.assertEqual(first.experiment_count, 2)
        self.assertEqual(first, self.registry.get_sealed("family-a"))

    def test_exact_duplicate_is_idempotent_but_conflicting_duplicate_rejected(self):
        digest = self.registry.register(entry())
        self.assertEqual(digest, self.registry.register(entry()))
        with self.assertRaises(PermissionError):
            self.registry.register(entry(outcome="SUCCEEDED"))

    def test_sealed_family_rejects_new_trials_and_resealing(self):
        self.registry.register(entry())
        self.registry.seal("family-a", now=NOW)
        with self.assertRaises(PermissionError):
            self.registry.register(entry("trial-2"))
        with self.assertRaises(PermissionError):
            self.registry.seal("family-a", now=NOW)

    def test_seal_requires_existing_family_and_minimum_inventory(self):
        with self.assertRaises(KeyError):
            self.registry.seal("missing", now=NOW)
        self.registry.register(entry())
        with self.assertRaises(PermissionError):
            self.registry.seal("family-a", now=NOW, minimum_experiments=2)

    def test_rejects_naive_or_invalid_records(self):
        with self.assertRaises(ValueError):
            entry(started_at=datetime(2026, 12, 23))
        with self.assertRaises(ValueError):
            entry(outcome="UNKNOWN")

    def test_timeout_rejects_boolean_nonfinite_and_excessive_values(self):
        for value in (True, 0, -1, math.nan, math.inf, 301):
            with self.subTest(timeout=value):
                with self.assertRaises(ValueError):
                    AppendOnlyExperimentRegistry(self.db, timeout=value)

    def test_configured_timeout_controls_sqlite_busy_timeout(self):
        registry = AppendOnlyExperimentRegistry(self.db, timeout=0.25)
        db = registry._connect()
        try:
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], 250)
        finally:
            db.close()

    def test_sealed_family_rejects_out_of_band_inventory_insert(self):
        self.registry.register(entry())
        self.registry.seal("family-a", now=NOW)
        with sqlite3.connect(self.db) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "sealed experiment family"):
                db.execute(
                    "INSERT INTO experiment_inventory VALUES(?,?,?)",
                    ("family-a", "out-of-band-trial", '{"experiment_id":"out-of-band-trial"}'),
                )
        self.assertEqual(self.registry.get_sealed("family-a").experiment_count, 1)

    def test_out_of_band_inventory_tampering_is_detected_after_seal(self):
        self.registry.register(entry())
        self.registry.seal("family-a", now=NOW)
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TRIGGER experiment_inventory_no_update")
            db.execute("UPDATE experiment_inventory SET canonical_json=? WHERE experiment_id=?",
                       ('{"tampered":true}', "trial-1"))
        with self.assertRaisesRegex(RuntimeError, "完整性校验失败"):
            self.registry.get_sealed("family-a")


if __name__ == "__main__":
    unittest.main()

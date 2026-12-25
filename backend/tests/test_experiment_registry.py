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
        digest = self.registry.register(entry())
        self.registry.seal("family-a", now=NOW)
        self.assertEqual(self.registry.register(entry()), digest)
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

    def test_active_run_blocks_family_seal_until_atomic_completion(self):
        self.assertTrue(self.registry.begin_run(
            "family-a", "active-trial", started_at=NOW,
            context={"worker_id": "worker-a", "lease_token_sha256": H},
        ))
        self.assertEqual(len(self.registry.list_active_runs("family-a")), 1)
        with sqlite3.connect(self.db) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "completion event"):
                db.execute(
                    "UPDATE experiment_active_runs SET active=0 WHERE experiment_id=?",
                    ("active-trial",),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "history is retained"):
                db.execute(
                    "DELETE FROM experiment_active_runs WHERE experiment_id=?",
                    ("active-trial",),
                )
        with self.assertRaisesRegex(PermissionError, "活跃运行"):
            self.registry.seal("family-a", now=NOW + timedelta(minutes=1))
        with self.assertRaisesRegex(PermissionError, "开始时间"):
            self.registry.complete_run(entry(
                "active-trial", outcome="SUCCEEDED",
                started_at=NOW + timedelta(seconds=1),
                finished_at=NOW + timedelta(seconds=3),
            ))
        self.registry.complete_run(entry(
            "active-trial", outcome="SUCCEEDED",
            started_at=NOW, finished_at=NOW + timedelta(seconds=2),
        ))
        self.assertEqual(self.registry.list_active_runs("family-a"), ())
        self.assertEqual(
            [event["action"] for event in self.registry.run_events("active-trial")],
            ["STARTED", "COMPLETED"],
        )
        self.assertEqual(
            self.registry.run_events("active-trial")[-1]["context"],
            {"lease_token_sha256": H, "worker_id": "worker-a"},
        )
        self.assertEqual(
            self.registry.seal("family-a", now=NOW + timedelta(minutes=2)).experiment_count,
            1,
        )

    def test_active_run_start_is_idempotent_and_conflicts_are_rejected(self):
        self.assertTrue(self.registry.begin_run(
            "family-a", "active-trial", started_at=NOW, context={"worker": "a"},
        ))
        self.assertFalse(self.registry.begin_run(
            "family-a", "active-trial", started_at=NOW, context={"worker": "a"},
        ))
        with self.assertRaises(PermissionError):
            self.registry.begin_run(
                "family-a", "active-trial", started_at=NOW, context={"worker": "b"},
            )

    def test_active_run_can_only_be_cancelled_after_external_exit_confirmation(self):
        self.registry.begin_run(
            "family-a", "orphan-trial", started_at=NOW,
            context={"worker_id": "worker-orphan"},
        )
        with self.assertRaisesRegex(PermissionError, "外部权威确认"):
            self.registry.cancel_run(
                "orphan-trial", family_id="family-a",
                confirmed_not_running=False,
            )
        self.assertTrue(self.registry.cancel_run(
            "orphan-trial", family_id="family-a",
            confirmed_not_running=True,
        ))
        self.assertEqual(self.registry.list_active_runs(), ())
        self.assertEqual(
            self.registry.run_events("orphan-trial")[-1]["action"],
            "CANCELLED_BEFORE_START",
        )

    def test_sealed_family_rejects_new_active_run(self):
        self.registry.register(entry())
        self.registry.seal("family-a", now=NOW)
        with self.assertRaisesRegex(PermissionError, "已封存"):
            self.registry.begin_run(
                "family-a", "after-seal", started_at=NOW + timedelta(minutes=1),
            )

    def test_rejects_naive_or_invalid_records(self):
        with self.assertRaises(ValueError):
            entry(started_at=datetime(2026, 12, 23))
        with self.assertRaises(ValueError):
            entry(outcome="UNKNOWN")

    def test_legacy_active_run_table_migrates_to_audited_state_column(self):
        legacy_db = Path(self.tmp.name) / "legacy.sqlite3"
        with sqlite3.connect(legacy_db) as db:
            db.execute("""
                CREATE TABLE experiment_active_runs(
                    experiment_id TEXT PRIMARY KEY,
                    family_id TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    context_json TEXT NOT NULL
                )
            """)
        migrated = AppendOnlyExperimentRegistry(legacy_db)
        columns = {row[1] for row in sqlite3.connect(legacy_db).execute(
            "PRAGMA table_info(experiment_active_runs)"
        )}
        self.assertIn("active", columns)
        self.assertTrue(migrated.begin_run(
            "family-a", "migrated-trial", started_at=NOW,
            context={"migration": "legacy"},
        ))
        migrated.complete_run(entry(
            "migrated-trial", outcome="SUCCEEDED",
            started_at=NOW, finished_at=NOW + timedelta(seconds=2),
        ))
        self.assertEqual(migrated.list_active_runs(), ())
        self.assertEqual(
            [event["action"] for event in migrated.run_events("migrated-trial")],
            ["STARTED", "COMPLETED"],
        )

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

"""SHA-256 integrity checks for offline SQLite backup and restore."""
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from qiyun.database_recovery import (
    DatabaseRecoveryError, backup_database, restore_database, _publish_temp,
)


class DatabaseRecoveryDigestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source.sqlite3"
        with sqlite3.connect(self.source) as db:
            db.execute("CREATE TABLE ledger(id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO ledger(value) VALUES('immutable-paper-row')")

    def tearDown(self):
        self.temp.cleanup()

    def test_backup_returns_sha256_of_published_artifact(self):
        backup = self.root / "backup.sqlite3"
        result = backup_database(self.source, backup)
        expected = hashlib.sha256(backup.read_bytes()).hexdigest()
        self.assertEqual(result["sha256"], expected)
        self.assertEqual(len(result["sha256"]), 64)

    def test_restore_accepts_matching_expected_sha256(self):
        backup = self.root / "backup.sqlite3"
        result = backup_database(self.source, backup)
        restored = self.root / "restored.sqlite3"
        restored_result = restore_database(
            backup, restored, expected_sha256=result["sha256"]
        )
        self.assertTrue(restored_result["check"]["ok"])
        with sqlite3.connect(restored) as db:
            self.assertEqual(
                db.execute("SELECT value FROM ledger").fetchone()[0],
                "immutable-paper-row",
            )

    def test_restore_rejects_mismatched_sha256_before_publication(self):
        backup = self.root / "backup.sqlite3"
        backup_database(self.source, backup)
        destination = self.root / "restore-target.sqlite3"
        with self.assertRaisesRegex(DatabaseRecoveryError, "SHA-256"):
            restore_database(backup, destination, expected_sha256="0" * 64)
        self.assertFalse(destination.exists())

    def test_restore_rejects_malformed_expected_sha256(self):
        backup = self.root / "backup.sqlite3"
        backup_database(self.source, backup)
        with self.assertRaisesRegex(ValueError, "64位小写SHA-256"):
            restore_database(
                backup, self.root / "restore-target.sqlite3",
                expected_sha256="not-a-digest",
            )

    def test_existing_destination_is_preserved_on_digest_mismatch(self):
        backup = self.root / "backup.sqlite3"
        backup_database(self.source, backup)
        destination = self.root / "restore-target.sqlite3"
        destination.write_bytes(b"keep-existing-target")
        with self.assertRaises(DatabaseRecoveryError):
            restore_database(
                backup, destination, overwrite=True, expected_sha256="f" * 64
            )
        self.assertEqual(destination.read_bytes(), b"keep-existing-target")

    def test_atomic_no_clobber_publication_rejects_destination_race(self):
        temporary = self.root / ".staged-backup.tmp"
        destination = self.root / "backup.sqlite3"
        temporary.write_bytes(b"new-backup")
        destination.write_bytes(b"racing-writer-won")
        with self.assertRaisesRegex(DatabaseRecoveryError, "拒绝覆盖"):
            _publish_temp(temporary, destination, overwrite=False)
        self.assertEqual(destination.read_bytes(), b"racing-writer-won")
        self.assertEqual(temporary.read_bytes(), b"new-backup")

    def test_atomic_no_clobber_publication_creates_missing_destination(self):
        temporary = self.root / ".staged-backup.tmp"
        destination = self.root / "backup.sqlite3"
        temporary.write_bytes(b"new-backup")
        _publish_temp(temporary, destination, overwrite=False)
        self.assertEqual(destination.read_bytes(), b"new-backup")
        self.assertFalse(temporary.exists())


if __name__ == "__main__":
    unittest.main()

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing

from qiyun.database_recovery import (
    DatabaseRecoveryError, backup_database, check_database, restore_database,
)


class DatabaseRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "paper.sqlite3"
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("CREATE TABLE accounts(account_id TEXT PRIMARY KEY)")
            conn.execute("CREATE TABLE events(event_id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(account_id), value TEXT NOT NULL)")
            conn.execute("INSERT INTO accounts VALUES('acct')")
            conn.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def test_integrity_and_foreign_key_check(self):
        result = check_database(self.db)
        self.assertTrue(result["ok"])
        self.assertEqual(result["integrity"], ("ok",))
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("INSERT INTO events(account_id,value) VALUES('missing','x')")
            conn.commit()
            conn.commit()
        result = check_database(self.db)
        self.assertFalse(result["ok"])
        self.assertTrue(result["foreign_key_errors"])

    def test_online_backup_and_restore(self):
        backup = self.root / "backup.sqlite3"
        restored = self.root / "restored.sqlite3"
        report = backup_database(self.db, backup)
        self.assertTrue(report["check"]["ok"])
        restored_report = restore_database(backup, restored)
        self.assertTrue(restored_report["check"]["ok"])
        with closing(sqlite3.connect(restored)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 1)

    def test_backup_never_overwrites_existing_backup(self):
        backup = self.root / "backup.sqlite3"
        backup.write_bytes(b"keep-existing")
        with self.assertRaises(DatabaseRecoveryError):
            backup_database(self.db, backup)
        self.assertEqual(backup.read_bytes(), b"keep-existing")

    def test_restore_requires_explicit_offline_overwrite(self):
        backup = self.root / "backup.sqlite3"
        destination = self.root / "destination.sqlite3"
        backup_database(self.db, backup)
        destination.write_bytes(b"existing")
        with self.assertRaises(DatabaseRecoveryError):
            restore_database(backup, destination)
        self.assertEqual(destination.read_bytes(), b"existing")
        result = restore_database(backup, destination, overwrite=True)
        self.assertTrue(result["check"]["ok"])

    def test_corrupt_backup_is_rejected(self):
        corrupt = self.root / "corrupt.sqlite3"
        corrupt.write_bytes(b"not a sqlite database")
        with self.assertRaises(DatabaseRecoveryError):
            restore_database(corrupt, self.root / "restored.sqlite3")

    def test_process_crash_before_commit_rolls_back_on_restart(self):
        script = r'''import os, sqlite3, sys
p=sys.argv[1]
db=sqlite3.connect(p, isolation_level=None)
db.execute("PRAGMA synchronous=FULL")
db.execute("BEGIN IMMEDIATE")
db.execute("INSERT INTO events(account_id,value) VALUES('acct','uncommitted')")
os._exit(73)
'''
        result = subprocess.run([sys.executable, "-c", script, str(self.db)], check=False)
        self.assertEqual(result.returncode, 73)
        report = check_database(self.db)
        self.assertTrue(report["ok"])
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    def test_concurrent_writers_serialize_without_lost_updates(self):
        errors = []
        barrier = threading.Barrier(8)

        def writer(index):
            try:
                barrier.wait()
                with closing(sqlite3.connect(self.db, timeout=10, isolation_level=None)) as conn:
                    conn.execute("PRAGMA busy_timeout=10000")
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute("INSERT INTO events(account_id,value) VALUES('acct',?)", (str(index),))
                    conn.commit()
            except Exception as exc:  # surfaced in the parent test thread
                errors.append(repr(exc))

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
        self.assertFalse(any(thread.is_alive() for thread in threads), "writer thread timed out")
        self.assertEqual(errors, [])
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 8)

    def test_missing_database_fails_closed(self):
        with self.assertRaises(DatabaseRecoveryError):
            check_database(self.root / "missing.sqlite3")

    def test_readonly_uri_safely_handles_uri_significant_filename_characters(self):
        unusual = self.root / "paper?#percent%20.sqlite3"
        with closing(sqlite3.connect(unusual)) as conn:
            conn.execute("CREATE TABLE marker(value TEXT NOT NULL)")
            conn.execute("INSERT INTO marker VALUES('intact')")
            conn.commit()
        result = check_database(unusual)
        self.assertTrue(result["ok"])
        backup = self.root / "unusual-backup.sqlite3"
        report = backup_database(unusual, backup)
        self.assertTrue(report["check"]["ok"])

    def test_backup_rejects_noncanonical_pages_and_sleep_values(self):
        for pages in (True, False, 0, -1, 1.5, "2"):
            with self.subTest(pages=pages), self.assertRaisesRegex(ValueError, "pages"):
                backup_database(self.db, self.root / f"pages-{str(pages)}.sqlite3", pages=pages)
        for sleep in (True, False, -0.1, float("nan"), float("inf"), 10 ** 1000, "0.1"):
            with self.subTest(sleep=repr(sleep)), self.assertRaisesRegex(ValueError, "sleep"):
                backup_database(self.db, self.root / f"sleep-{str(sleep)}.sqlite3", sleep=sleep)


if __name__ == "__main__":
    unittest.main()

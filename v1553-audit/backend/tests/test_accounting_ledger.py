"""Accounting ledger read/setup behavior; fill writes are tested via unified coordinator."""
from pathlib import Path
import tempfile
import unittest
from decimal import Decimal
from qiyun.accounting_ledger import PersistentPaperAccountingLedger

class PersistentPaperAccountingLedgerTests(unittest.TestCase):
    def test_timeout_must_be_finite_positive_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "paper.sqlite3"
            for timeout in (True, False, 0, -1, float("nan"), float("inf"),
                            10 ** 1000, "1", 300.1):
                with self.subTest(timeout=repr(timeout)), self.assertRaisesRegex(ValueError, "timeout"):
                    PersistentPaperAccountingLedger(database, timeout=timeout)

    def test_configured_timeout_is_applied_to_sqlite_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = PersistentPaperAccountingLedger(Path(tmp) / "paper.sqlite3", timeout=0.25)
            self.assertEqual(ledger.timeout, 0.25)
            with ledger._session() as db:
                self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], 250)

    def test_account_identifiers_reject_control_characters(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = PersistentPaperAccountingLedger(Path(tmp) / "paper.sqlite3")
            with self.assertRaisesRegex(ValueError, "控制字符"):
                ledger.open_account("acct\\nmalformed", "1000")

    def test_open_account_idempotent_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = PersistentPaperAccountingLedger(Path(tmp) / "paper.sqlite3")
            ledger.open_account("acct", "100000")
            ledger.open_account("acct", "100000")
            snap = ledger.snapshot("acct")
            self.assertEqual(snap.cash, Decimal("100000"))
            self.assertEqual(snap.positions, {})
            with self.assertRaises(ValueError):
                ledger.open_account("acct", "90000")

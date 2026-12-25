"""Accounting ledger read/setup behavior; fill writes are tested via unified coordinator."""
from pathlib import Path
import tempfile
import unittest
import sqlite3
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
                ledger.open_account("acct\nmalformed", "1000")

    def test_accounting_fill_receipts_are_immutable(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "paper.sqlite3"
            ledger = PersistentPaperAccountingLedger(database)
            ledger.open_account("acct", "1000")
            with ledger._session() as db:
                db.execute(
                    """INSERT INTO accounting_fills(
                        fill_id,account_id,instrument,side,quantity,price,fees,
                        executed_at,payload_sha256,realized_pnl
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    ("fill-1", "acct", "600000.SH", "BUY", 100, "10", "1",
                     "2026-12-24T00:00:00+00:00", "a" * 64, "0"),
                )
                with self.assertRaisesRegex(sqlite3.IntegrityError, "accounting fills are immutable"):
                    db.execute("UPDATE accounting_fills SET price='11' WHERE fill_id='fill-1'")
                with self.assertRaisesRegex(Exception, "accounting fills are immutable"):
                    db.execute("DELETE FROM accounting_fills WHERE fill_id='fill-1'")
                self.assertEqual(
                    db.execute("SELECT price FROM accounting_fills WHERE fill_id='fill-1'").fetchone()[0],
                    "10",
                )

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

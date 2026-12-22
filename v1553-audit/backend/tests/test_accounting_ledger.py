"""Accounting ledger read/setup behavior; fill writes are tested via unified coordinator."""
from pathlib import Path
import tempfile
import unittest
from decimal import Decimal
from qiyun.accounting_ledger import PersistentPaperAccountingLedger

class PersistentPaperAccountingLedgerTests(unittest.TestCase):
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

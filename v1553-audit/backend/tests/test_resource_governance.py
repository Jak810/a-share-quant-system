from datetime import datetime, timezone
from contextlib import closing
from decimal import Decimal
import sqlite3
import multiprocessing
import tempfile
import unittest
from pathlib import Path

from qiyun.resource_governance import ResourceCostLedger


def _resource_reserve_worker(path, key, queue):
    try:
        ledger = ResourceCostLedger(path, timeout=20)
        now = datetime(2026, 12, 22, 2, 0, tzinfo=timezone.utc)
        result = ledger.reserve(account_id="research", category="COMPUTE", period="2026-12",
            idempotency_key=key, amount="60", evidence_ref="parallel-plan", now=now)
        queue.put(("ok", result.reservation_id))
    except Exception as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


class ResourceCostLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "cost.sqlite3")
        self.ledger = ResourceCostLedger(self.path)
        self.now = datetime(2026, 12, 22, 2, 0, tzinfo=timezone.utc)
        self.period = "2026-12"
        self.ledger.set_limit("research", "COMPUTE", self.period, "100", changed_by="operator", now=self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def reserve(self, key="job-1", amount="40"):
        return self.ledger.reserve(account_id="research", category="COMPUTE", period=self.period,
            idempotency_key=key, amount=amount, evidence_ref="plan:job", now=self.now)

    def test_reservation_reduces_available_budget(self):
        self.reserve()
        state = self.ledger.state("research", "COMPUTE", self.period)
        self.assertEqual(state.available, Decimal("60"))
        self.assertEqual(state.reserved, Decimal("40"))

    def test_hard_cap_blocks_new_reservation(self):
        self.reserve("a", "60")
        with self.assertRaisesRegex(PermissionError, "预算不足"):
            self.reserve("b", "41")

    def test_idempotent_reservation_returns_same_record(self):
        first = self.reserve()
        second = self.reserve()
        self.assertEqual(first, second)

    def test_idempotency_payload_conflict_rejected(self):
        self.reserve()
        with self.assertRaisesRegex(ValueError, "幂等键冲突"):
            self.reserve(amount="41")

    def test_settlement_records_actual_cost_not_estimate(self):
        reservation = self.reserve(amount="30")
        self.ledger.settle(reservation.reservation_id, actual_amount="35", evidence_ref="invoice:1", now=self.now)
        state = self.ledger.state("research", "COMPUTE", self.period)
        self.assertEqual(state.settled, Decimal("35"))
        self.assertEqual(state.available, Decimal("65"))

    def test_actual_overrun_is_recorded_and_blocks_future_reservation(self):
        reservation = self.reserve(amount="90")
        self.ledger.settle(reservation.reservation_id, actual_amount="110", evidence_ref="invoice:overrun", now=self.now)
        state = self.ledger.state("research", "COMPUTE", self.period)
        self.assertTrue(state.over_limit)
        with self.assertRaises(PermissionError):
            self.reserve("blocked", "1")

    def test_release_returns_reserved_capacity(self):
        reservation = self.reserve()
        self.ledger.release(reservation.reservation_id, reason="job cancelled before start", now=self.now)
        self.assertEqual(self.ledger.state("research", "COMPUTE", self.period).available, Decimal("100"))

    def test_terminal_reservation_cannot_be_settled_twice(self):
        reservation = self.reserve()
        self.ledger.settle(reservation.reservation_id, actual_amount="20", evidence_ref="invoice", now=self.now)
        with self.assertRaises(PermissionError):
            self.ledger.settle(reservation.reservation_id, actual_amount="20", evidence_ref="invoice2", now=self.now)

    def test_unknown_budget_fails_closed(self):
        with self.assertRaises(PermissionError):
            self.ledger.reserve(account_id="research", category="LLM", period=self.period,
                idempotency_key="x", amount="1", evidence_ref="plan", now=self.now)

    def test_invalid_money_and_naive_time_rejected(self):
        with self.assertRaises(ValueError):
            self.ledger.reserve(account_id="research", category="COMPUTE", period=self.period,
                idempotency_key="bad", amount="NaN", evidence_ref="plan", now=self.now)
        with self.assertRaises(ValueError):
            self.ledger.set_limit("research", "COMPUTE", self.period, "10", changed_by="op",
                now=datetime(2026, 12, 22))

    def test_cost_events_are_immutable(self):
        self.reserve()
        with closing(sqlite3.connect(self.path)) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE resource_cost_events SET evidence_ref='tampered'")


    def test_multiprocess_reservations_cannot_exceed_budget(self):
        ctx = multiprocessing.get_context("fork")
        queue = ctx.Queue()
        workers = [ctx.Process(target=_resource_reserve_worker, args=(self.path, f"race-{i}", queue))
                   for i in range(2)]
        for worker in workers:
            worker.start()
        results = [queue.get(timeout=20) for _ in workers]
        for worker in workers:
            worker.join(timeout=20)
            self.assertFalse(worker.is_alive())
            self.assertEqual(worker.exitcode, 0)
        self.assertEqual(sum(item[0] == "ok" for item in results), 1, results)
        self.assertEqual(sum(item[0] == "error" for item in results), 1, results)
        state = self.ledger.state("research", "COMPUTE", self.period)
        self.assertEqual(state.reserved, Decimal("60"))
        self.assertEqual(state.available, Decimal("40"))

    def test_utc_period_is_enforced(self):
        local = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            self.ledger.reserve(account_id="research", category="COMPUTE", period="2027-01",
                idempotency_key="wrong-period", amount="1", evidence_ref="plan", now=local)


if __name__ == "__main__":
    unittest.main()

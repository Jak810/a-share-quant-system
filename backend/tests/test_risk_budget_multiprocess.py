"""V1.38 multi-process competition for hierarchical risk-budget reservations.

All orders are paper-only. Each worker constructs its own coordinator and
SQLite connections; no Python coordinator or connection is shared.
"""
from __future__ import annotations

import multiprocessing
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal

from qiyun.models import RiskConfig
from qiyun.risk_policy import RiskPolicySnapshot
from qiyun.risk_revaluation import CentralRiskRevaluationService
from qiyun.risk_controlled_orders import RiskControlledOrderCoordinator
from qiyun.risk_budget import RiskBudgetLedger
from types import MappingProxyType

from test_risk_controlled_orders import TestSnapshotVerifier, make_snapshot, make_policy


def _reservation_worker(database, request, barrier, queue):
    """One independent process, coordinator, and set of SQLite connections."""
    try:
        coordinator = RiskControlledOrderCoordinator(
            database,
            risk_service=CentralRiskRevaluationService(make_policy()),
            snapshot_verifier=TestSnapshotVerifier(),
            max_snapshot_age_seconds=30,
            clock=lambda: 1_800_000_000,
            timeout=20,
        )
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(coordinator, token_secret=b"multi-process-paper-test-secret-32-bytes",
            ttl_seconds=60, clock=lambda: 1_800_000_000)
        barrier.wait(timeout=20)
        authorization = admission.admit(**request)
        queue.put(("ok", authorization.order_id, authorization.reservation_id, authorization.token))
    except Exception as exc:  # return child failures to the parent deterministically
        queue.put(("error", type(exc).__name__, str(exc)))


class RiskBudgetMultiProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "budget-race.sqlite3")
        self.budget = RiskBudgetLedger(self.db, timeout=20)
        for scope, key, limit in (
            ("ACCOUNT", "*", "150"),
            ("ASSET", "STOCK", "500"),
            ("STRATEGY", "alpha", "500"),
        ):
            self.budget.configure_limit("acct", scope, key, limit)

    def tearDown(self):
        self.tmp.cleanup()

    def _race(self, requests):
        # fork avoids importing the test runner in children; workers still create
        # every application object and database connection independently.
        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(len(requests))
        queue = ctx.Queue()
        processes = [ctx.Process(target=_reservation_worker,
                                 args=(self.db, request, barrier, queue))
                     for request in requests]
        for process in processes:
            process.start()
        results = [queue.get(timeout=35) for _ in processes]
        for process in processes:
            process.join(timeout=35)
            self.assertFalse(process.is_alive(), "worker process did not exit")
            self.assertEqual(process.exitcode, 0)
        return results

    @staticmethod
    def _request(nonce, reservation_key, client_order_id):
        return dict(
            account_id="acct", asset_type="STOCK", strategy_id="alpha",
            reservation_idempotency_key=reservation_key,
            client_order_id=client_order_id,
            instrument="600000.SH", side="BUY", quantity=100,
            price="10", stop_price="9",
            snapshot=make_snapshot(nonce=nonce),
        )

    def _assert_competition_for_scope(self, contested_scope):
        # Keep the other scopes loose so the selected hierarchical scope is the
        # one that rejects the losing order.
        limits = {"ACCOUNT": ("*", "500"), "ASSET": ("STOCK", "500"),
                  "STRATEGY": ("alpha", "500")}
        key, _ = limits[contested_scope]
        limits[contested_scope] = (key, "150")
        with closing(sqlite3.connect(self.db)) as db:
            for scope, (scope_key, amount) in limits.items():
                db.execute("UPDATE budget_limits SET limit_amount=? WHERE account_id='acct' AND scope=? AND scope_key=?",
                           (amount, scope, scope_key))
            db.commit()
        requests = [
            self._request("race-nonce-1", "race-res-1", "race-client-1"),
            self._request("race-nonce-2", "race-res-2", "race-client-2"),
        ]
        results = self._race(requests)
        successes = [item for item in results if item[0] == "ok"]
        failures = [item for item in results if item[0] == "error"]
        self.assertEqual(len(successes), 1, results)
        self.assertEqual(len(failures), 1, results)
        self.assertEqual(failures[0][1], "ValueError")
        self.assertIn("预算不足", failures[0][2])

        # The single successful reservation must consume each hierarchical scope
        # exactly once; no partial reservation may remain from the loser.
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
            state = self.budget.get_state("acct", scope, key)
            self.assertEqual(state.reserved, Decimal("101.3"))
            expected_available = Decimal("48.7") if scope == contested_scope else Decimal("398.7")
            self.assertEqual(state.available, expected_available)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM risk_snapshot_nonces").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_account_scope_serializes_competing_orders(self):
        self._assert_competition_for_scope("ACCOUNT")

    def test_asset_scope_serializes_competing_orders(self):
        self._assert_competition_for_scope("ASSET")

    def test_strategy_scope_serializes_competing_orders(self):
        self._assert_competition_for_scope("STRATEGY")

    def test_risk_lock_survives_process_boundary_and_blocks_reservation(self):
        RiskControlledOrderCoordinator(
            self.db, risk_service=CentralRiskRevaluationService(make_policy()),
            snapshot_verifier=TestSnapshotVerifier(), clock=lambda: 1_800_000_000,
            timeout=20)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("INSERT INTO risk_control_locks(account_id,locked,reason) VALUES('acct',1,'test lock')")
            db.commit()
        result = self._race([self._request("locked-nonce", "locked-res", "locked-client")])
        self.assertEqual(result[0][0], "error", result)
        self.assertEqual(result[0][1], "PermissionError")
        self.assertIn("锁定", result[0][2])
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, Decimal("0"))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 0)

    def test_same_order_concurrent_idempotent_retry_reserves_only_once(self):
        request = self._request("same-nonce", "same-reservation-key", "same-client-order")
        results = self._race([request, request])
        self.assertEqual([item[0] for item in results], ["ok", "ok"], results)
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(results[0][2], results[1][2])
        self.assertEqual(results[0][3], results[1][3])
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
            self.assertEqual(self.budget.get_state("acct", scope, key).reserved,
                             Decimal("101.3"))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM budget_events WHERE event_type='RISK_CONTROLLED_RESERVED'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM risk_snapshot_nonces").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()

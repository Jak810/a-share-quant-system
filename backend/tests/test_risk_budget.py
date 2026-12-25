from support.unsafe_builders import reserve_uncontrolled_for_test
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
import sqlite3

from qiyun.risk_budget import RiskBudgetLedger


class RiskBudgetLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "budget.sqlite3"
        self.ledger = RiskBudgetLedger(self.db)
        for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 70),
                                  ("ASSET", "ETF", 50), ("STRATEGY", "alpha", 40),
                                  ("STRATEGY", "beta", 40)):
            self.ledger.configure_limit("acct-1", scope, key, limit)
        self.kw = dict(account_id="acct-1", asset_type="STOCK", strategy_id="alpha",
                       amount=30, idempotency_key="intent-1", policy_id="risk-v1",
                       policy_version="1.0", policy_sha256="a" * 64)

    def tearDown(self):
        self.tmp.cleanup()

    def reserve(self, **overrides):
        args = dict(self.kw); args.update(overrides)
        return reserve_uncontrolled_for_test(self.ledger, **args)

    def test_hierarchical_reserve_updates_all_three_buckets(self):
        r = self.reserve()
        self.assertEqual(r.status, "OPEN")
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
            state = self.ledger.get_state("acct-1", scope, key)
            self.assertEqual(state.reserved, Decimal("30"))
            self.assertEqual(state.available, state.limit - Decimal("30"))

    def test_idempotent_reserve_returns_same_reservation(self):
        a, b = self.reserve(), self.reserve()
        self.assertEqual(a.reservation_id, b.reservation_id)
        self.assertEqual(self.ledger.get_state("acct-1", "ACCOUNT", "*").reserved, Decimal("30"))

    def test_idempotent_reserve_normalizes_equivalent_decimal_input(self):
        first = self.reserve(amount="30.0")
        second = self.reserve(amount=Decimal("30.000"))
        self.assertEqual(first.reservation_id, second.reservation_id)

    def test_idempotency_key_payload_conflict_rejected(self):
        self.reserve()
        with self.assertRaisesRegex(ValueError, "幂等键"):
            self.reserve(amount=31)

    def test_missing_any_hierarchy_budget_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "预算未配置"):
            self.reserve(strategy_id="not-configured")

    def test_budget_insufficient_at_strategy_level(self):
        with self.assertRaisesRegex(ValueError, "预算不足.*STRATEGY"):
            self.reserve(amount=41)

    def test_budget_insufficient_at_account_level(self):
        self.ledger.configure_limit("acct-1", "ACCOUNT", "*", 20)
        with self.assertRaisesRegex(ValueError, "预算不足.*ACCOUNT"):
            self.reserve()




    def test_unknown_freezes_and_cannot_be_released(self):
        r = self.reserve()
        self.ledger.mark_unknown(r.reservation_id, reason="券商回报状态不明")
        unknown = self.ledger.get_reservation(r.reservation_id)
        self.assertEqual(unknown.status, "UNKNOWN")
        self.assertEqual(unknown.remaining, Decimal("30"))
        with self.assertRaisesRegex(ValueError, "保持冻结"):
            self.ledger.release_terminal(r.reservation_id, terminal_status="CANCELLED", confirmation_id="ack")
        self.assertEqual(self.ledger.get_state("acct-1", "ACCOUNT", "*").reserved, Decimal("30"))


    def test_rejects_unconfirmed_or_nonterminal_release(self):
        r = self.reserve()
        with self.assertRaisesRegex(ValueError, "仅明确确认"):
            self.ledger.release_terminal(r.reservation_id, terminal_status="OPEN", confirmation_id="x")
        with self.assertRaises(PermissionError):
            self.ledger.release_terminal(r.reservation_id, terminal_status="CANCELLED", confirmation_id="x")




    def test_budget_limit_cannot_be_cut_below_usage(self):
        self.reserve()
        with self.assertRaisesRegex(ValueError, "低于已预留"):
            self.ledger.configure_limit("acct-1", "ACCOUNT", "*", 20)

    def test_stock_and_etf_category_budgets_are_independent_but_share_account_pool(self):
        self.ledger.configure_limit("acct-1", "STRATEGY", "alpha", 60)
        stock = self.reserve(amount=30)
        etf = reserve_uncontrolled_for_test(self.ledger, account_id="acct-1", asset_type="ETF", strategy_id="alpha",
                                  amount=20, idempotency_key="etf-1", policy_id="p", policy_version="1",
                                  policy_sha256="d" * 64)
        self.assertEqual(stock.asset_type, "STOCK")
        self.assertEqual(etf.asset_type, "ETF")
        self.assertEqual(self.ledger.get_state("acct-1", "ASSET", "STOCK").reserved, Decimal("30"))
        self.assertEqual(self.ledger.get_state("acct-1", "ASSET", "ETF").reserved, Decimal("20"))
        self.assertEqual(self.ledger.get_state("acct-1", "ACCOUNT", "*").reserved, Decimal("50"))

    def test_asset_and_account_are_isolated(self):
        self.reserve()
        self.ledger.configure_limit("acct-2", "ACCOUNT", "*", 50)
        self.ledger.configure_limit("acct-2", "ASSET", "ETF", 40)
        self.ledger.configure_limit("acct-2", "STRATEGY", "alpha", 30)
        self.assertEqual(self.ledger.get_state("acct-2", "ACCOUNT", "*").reserved, Decimal("0"))
        with self.assertRaisesRegex(ValueError, "预算未配置"):
            reserve_uncontrolled_for_test(self.ledger, account_id="acct-2", asset_type="STOCK", strategy_id="alpha",
                                amount=1, idempotency_key="x", policy_id="p", policy_version="1",
                                policy_sha256="b" * 64)

    def test_rejects_invalid_amounts_and_policy_hash(self):
        for value in (0, -1, float("nan"), float("inf"), True, "abc"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.reserve(amount=value)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.reserve(policy_sha256="bad")

    def test_committed_risk_cannot_be_released_by_caller_supplied_evidence_id(self):
        reservation = self.reserve()
        with self.ledger._session() as db:
            db.execute("BEGIN IMMEDIATE")
            for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
                db.execute("UPDATE budget_limits SET reserved_amount='0',committed_amount='30' WHERE account_id=? AND scope=? AND scope_key=?",
                           ("acct-1", scope, key))
            db.execute("UPDATE reservations SET remaining='0',committed='30',status='PARTIALLY_FILLED' WHERE reservation_id=?",
                       (reservation.reservation_id,))
            db.commit()
        with self.assertRaisesRegex(PermissionError, "不是独立持仓减仓证据"):
            self.ledger.release_committed(reservation_id=reservation.reservation_id,
                release_id="caller-release", risk_amount=10, evidence_id="caller-asserted-proof")
        current = self.ledger.get_reservation(reservation.reservation_id)
        self.assertEqual(current.committed, Decimal("30"))
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
            self.assertEqual(self.ledger.get_state("acct-1", scope, key).committed, Decimal("30"))

    def test_event_log_is_append_only(self):
        self.reserve()
        conn = sqlite3.connect(self.db)
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE budget_events SET event_type='TAMPERED'")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM budget_events")
        finally:
            conn.close()

    def test_concurrent_reservations_never_overdraw(self):
        # The account cap is 100; each reservation is 15, so at most six fit.
        def one(i):
            try:
                return reserve_uncontrolled_for_test(self.ledger, account_id="acct-1", asset_type="STOCK", strategy_id="alpha",
                    amount=15, idempotency_key=f"parallel-{i}", policy_id="p", policy_version="1",
                    policy_sha256="c" * 64).reservation_id
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(one, range(12)))
        self.assertEqual(sum(x is not None for x in results), 2)  # strategy cap is 40
        self.assertEqual(self.ledger.get_state("acct-1", "STRATEGY", "alpha").reserved, Decimal("30"))

    def test_restart_recovers_reservations_and_balances(self):
        r = self.reserve()
        reopened = RiskBudgetLedger(self.db)
        self.assertEqual(reopened.get_reservation(r.reservation_id).remaining, Decimal("30"))
        self.assertEqual(reopened.get_state("acct-1", "ACCOUNT", "*").reserved, Decimal("30"))

    def test_audit_events_include_policy_version(self):
        self.reserve()
        event = self.ledger.list_events("acct-1")[-1]
        self.assertEqual(event["payload"]["policy_version"], "1.0")


if __name__ == "__main__":
    unittest.main()

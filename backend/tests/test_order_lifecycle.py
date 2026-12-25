"""Order lifecycle non-fill transitions; fill writes are tested via unified coordinator."""
from support.unsafe_builders import reserve_uncontrolled_for_test, create_paper_order_uncontrolled_for_test
from pathlib import Path
import tempfile
import unittest
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.order_lifecycle import OrderLifecycleLedger

class OrderLifecycleTests(unittest.TestCase):
    def test_create_ack_cancel_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "shared.sqlite3"
            budget = RiskBudgetLedger(db)
            for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
                budget.configure_limit("acct", scope, key, limit)
            r = reserve_uncontrolled_for_test(budget, account_id="acct", asset_type="STOCK", strategy_id="alpha", amount=30,
                idempotency_key="r1", policy_id="p1", policy_version="1", policy_sha256="a"*64)
            orders = OrderLifecycleLedger(db)
            order = create_paper_order_uncontrolled_for_test(orders, reservation_id=r.reservation_id, client_order_id="c1",
                instrument="600000.SH", side="BUY", quantity=100)
            orders.acknowledge(order.order_id, acknowledgement_id="ack1")
            orders.request_cancel(order.order_id, request_id="cancel1")
            with self.assertRaises(PermissionError):
                orders.confirm_cancel(order.order_id, confirmation_id="confirmed1")
            self.assertEqual(orders.get_order(order.order_id).status, "CANCEL_PENDING")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)

    def test_reject_legacy_api_fails_closed_and_retains_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "shared.sqlite3"
            budget = RiskBudgetLedger(db)
            for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
                budget.configure_limit("acct", scope, key, limit)
            r = reserve_uncontrolled_for_test(budget, account_id="acct", asset_type="STOCK", strategy_id="alpha", amount=30,
                idempotency_key="r-reject-closed", policy_id="p1", policy_version="1", policy_sha256="a"*64)
            orders = OrderLifecycleLedger(db)
            order = create_paper_order_uncontrolled_for_test(orders, reservation_id=r.reservation_id, client_order_id="c-reject-closed",
                instrument="600000.SH", side="BUY", quantity=100)
            with self.assertRaises(PermissionError):
                orders.reject_order(order.order_id, rejection_id="caller-invented", reason="caller says rejected")
            self.assertEqual(orders.get_order(order.order_id).status, "CREATED")
            self.assertEqual(budget.get_reservation(r.reservation_id).remaining, 30)
            self.assertEqual(budget.get_reservation(r.reservation_id).status, "OPEN")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)

    def test_unknown_recovery_rejects_caller_supplied_confirmation_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "shared.sqlite3"
            budget = RiskBudgetLedger(db)
            for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
                budget.configure_limit("acct", scope, key, limit)
            r = reserve_uncontrolled_for_test(budget, account_id="acct", asset_type="STOCK", strategy_id="alpha", amount=30,
                idempotency_key="r-unknown", policy_id="p1", policy_version="1", policy_sha256="a"*64)
            orders = OrderLifecycleLedger(db)
            order = create_paper_order_uncontrolled_for_test(orders, reservation_id=r.reservation_id, client_order_id="c-unknown",
                instrument="600000.SH", side="BUY", quantity=100)
            orders.mark_unknown(order.order_id, reason="ambiguous result")
            self.assertTrue(any(e["event_type"] == "ORDER_UNKNOWN_BUDGET_FROZEN" for e in budget.list_events("acct")))
            with self.assertRaises(PermissionError):
                orders.reconcile_unknown_cancel(order.order_id, authoritative_confirmation_id="caller-asserted")
            self.assertEqual(budget.get_reservation(r.reservation_id).status, "UNKNOWN")
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)


    def test_unknown_order_cannot_be_acknowledged_by_legacy_paper_ack_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "shared.sqlite3"
            budget = RiskBudgetLedger(db)
            for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
                budget.configure_limit("acct", scope, key, limit)
            reservation = reserve_uncontrolled_for_test(
                budget, account_id="acct", asset_type="STOCK", strategy_id="alpha", amount=30,
                idempotency_key="r-unknown-ack", policy_id="p1", policy_version="1", policy_sha256="a"*64)
            orders = OrderLifecycleLedger(db)
            order = create_paper_order_uncontrolled_for_test(
                orders, reservation_id=reservation.reservation_id, client_order_id="c-unknown-ack",
                instrument="600000.SH", side="BUY", quantity=100)
            orders.mark_unknown(order.order_id, reason="submission outcome ambiguous")
            with self.assertRaises(ValueError):
                orders.acknowledge(order.order_id, acknowledgement_id="caller-asserted-ack")
            self.assertEqual(orders.get_order(order.order_id).status, "UNKNOWN")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).status, "UNKNOWN")
            self.assertEqual(budget.get_reservation(reservation.reservation_id).remaining, 30)
            self.assertEqual(budget.get_state("acct", "ACCOUNT", "*").reserved, 30)

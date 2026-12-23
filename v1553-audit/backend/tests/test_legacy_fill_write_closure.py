"""Security regression tests: independent legacy fill writers must fail closed."""
from support.unsafe_builders import reserve_uncontrolled_for_test, create_paper_order_uncontrolled_for_test
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from qiyun.accounting_ledger import PersistentPaperAccountingLedger
from qiyun.order_lifecycle import OrderLifecycleLedger
from qiyun.risk_budget import RiskBudgetLedger


class LegacyFillWriteClosureTests(unittest.TestCase):
    def test_test_only_crypto_fixtures_are_absent_from_runtime_package(self):
        import qiyun.reconciliation as reconciliation
        self.assertFalse(hasattr(reconciliation, "HMACFixtureVerifier"))
        self.assertFalse(hasattr(reconciliation, "HMACFixtureApprovalVerifier"))

    def test_uncontrolled_fixture_builders_are_absent_from_runtime_api(self):
        self.assertFalse(hasattr(RiskBudgetLedger, "_reserve_uncontrolled_for_test"))
        self.assertFalse(hasattr(OrderLifecycleLedger, "_create_paper_order_uncontrolled_for_test"))
        self.assertFalse(hasattr(RiskBudgetLedger, "reserve_uncontrolled_for_test"))
        self.assertFalse(hasattr(OrderLifecycleLedger, "create_paper_order_uncontrolled_for_test"))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "shared.sqlite3"
        self.budget = RiskBudgetLedger(self.db)
        for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
            self.budget.configure_limit("acct", scope, key, limit)
        self.reservation = reserve_uncontrolled_for_test(self.budget, account_id="acct", asset_type="STOCK", strategy_id="alpha",
            amount=30, idempotency_key="r1", policy_id="p1", policy_version="1", policy_sha256="a" * 64)
        self.orders = OrderLifecycleLedger(self.db)
        self.accounting = PersistentPaperAccountingLedger(self.db)
        self.accounting.open_account("acct", "100000")
        self.order = create_paper_order_uncontrolled_for_test(self.orders, reservation_id=self.reservation.reservation_id,
            client_order_id="c1", instrument="600000.SH", side="BUY", quantity=100)
        self.orders.acknowledge(self.order.order_id, acknowledgement_id="ack1")

    def tearDown(self):
        self.tmp.cleanup()

    def test_budget_direct_commit_is_closed(self):
        with self.assertRaisesRegex(PermissionError, "UnifiedFillCoordinator"):
            self.budget.commit_fill(reservation_id=self.reservation.reservation_id, fill_id="f1", risk_amount=5)
        self.assertEqual(self.budget.get_reservation(self.reservation.reservation_id).remaining, 30)

    def test_order_direct_fill_is_closed(self):
        with self.assertRaisesRegex(PermissionError, "UnifiedFillCoordinator"):
            self.orders.record_fill(order_id=self.order.order_id, fill_id="f1", quantity=100, risk_amount=5)
        self.assertEqual(self.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_accounting_direct_fill_is_closed(self):
        with self.assertRaisesRegex(PermissionError, "UnifiedFillCoordinator"):
            self.accounting.apply_fill(account_id="acct", fill_id="f1", instrument="600000.SH", side="BUY",
                quantity=100, price="10", fees="1", executed_at=datetime.now(timezone.utc))
        snap = self.accounting.snapshot("acct")
        self.assertEqual(snap.cash, 100000)
        self.assertEqual(snap.positions, {})

    def test_only_coordinator_records_fill_across_books(self):
        from qiyun.unified_fill import UnifiedFillCoordinator
        from qiyun.models import RiskConfig
        from qiyun.risk_policy import RiskPolicySnapshot
        from qiyun.risk_revaluation import CentralRiskRevaluationService
        from types import MappingProxyType
        policy = RiskPolicySnapshot(policy_id="p1", version="1", status="draft", config=RiskConfig(),
            effective_from=None, approved_by=None, approved_at=None,
            parameter_status=MappingProxyType({"risk_per_trade": "unapproved"}), content_sha256="a"*64)
        from qiyun.risk_controlled_orders import PortfolioSnapshot, PortfolioRiskInputs, snapshot_content_sha256
        from qiyun.risk_revaluation import RiskPosition
        from qiyun.risk_exposure import Holding, Component
        from qiyun.unified_portfolio_risk import LiquidityObservation, UnifiedPortfolioRiskLimits
        from decimal import Decimal
        from datetime import datetime, timezone
        import time
        class Verifier:
            def verify(self, snapshot): return snapshot.source_signature == "test"
        class ExecutionVerifier:
            def is_source_authorized(self, account_id, source_id):
                return account_id == "acct" and source_id == "test-source"
            def verify(self, report): return report.source_signature == "test-execution"
        coordinator = UnifiedFillCoordinator(self.db, risk_revaluation_service=CentralRiskRevaluationService(policy),
            fill_snapshot_verifier=Verifier(), execution_report_verifier=ExecutionVerifier())
        observed = time.time()
        as_of = datetime.fromtimestamp(observed, timezone.utc).date()
        post_position = RiskPosition("600000.SH", 100, Decimal("1"), Decimal("0.99"), 0)
        portfolio = PortfolioRiskInputs(
            holdings=(Holding("600000.SH", "STOCK", Decimal("100")),), etf_components={},
            security_metadata={"600000.SH": Component("600000.SH", Decimal("1"), "银行", ("金融",))},
            liquidity={"600000.SH": LiquidityObservation("600000.SH", Decimal("1000000"), as_of, "test", 60)},
            correlations=(), as_of=as_of,
            limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("1"), max_theme_weight=Decimal("1"), max_correlation_cluster_weight=Decimal("1")))
        snap = PortfolioSnapshot("acct", "test-source", observed, "nonce-1", "100000", (post_position,), "", "test", portfolio)
        snap = PortfolioSnapshot(**(snap.__dict__ | {"content_sha256": snapshot_content_sha256(snap)}))
        executed_at = datetime.now(timezone.utc)
        from qiyun.execution_evidence import ExecutionReport, execution_report_sha256
        report = ExecutionReport("acct", "test-source", "broker-exec-1", 1, 100,
            self.order.order_id, "600000.SH", "BUY", 100, "1", "1", executed_at,
            "report-nonce-1", "", "test-execution")
        report = ExecutionReport(**(report.__dict__ | {"content_sha256": execution_report_sha256(report)}))
        result = coordinator.post_fill(order_id=self.order.order_id, fill_id="unified-1", quantity=100,
            risk_amount="1.1300", price="1", fees="1", executed_at=executed_at,
            risk_inputs=dict(instrument="600000.SH", side="BUY", quantity=100, price="1", stop_price="0.99",
                positions=(), account_equity="100000"), fill_snapshot=snap, execution_report=report)
        self.assertEqual(result["order_status"], "FILLED")
        self.assertEqual(self.orders.get_order(self.order.order_id).filled_quantity, 100)
        self.assertEqual(self.accounting.snapshot("acct").positions, {"600000.SH": 100})


if __name__ == "__main__":
    unittest.main()

import tempfile
from pathlib import Path
import unittest
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from qiyun.central_risk_service import CentralRiskService
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.order_lifecycle import OrderLifecycleLedger
from qiyun.central_risk_service import CentralRiskResult
from qiyun.risk_exposure import ExposureSnapshot, MarketValueExposureLedger, ConcentrationLedger
from qiyun.risk_policy import RiskPolicySnapshot
from qiyun.models import RiskConfig
from support.unsafe_builders import reserve_uncontrolled_for_test


class ClosedLegacyEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "paper.sqlite3"
        self.budget = RiskBudgetLedger(self.db)
        self.orders = OrderLifecycleLedger(self.db)
        self.service = CentralRiskService(self.budget)

    def tearDown(self):
        self.tmp.cleanup()

    def test_direct_budget_reserve_is_closed(self):
        with self.assertRaisesRegex(PermissionError, "RiskControlledOrderCoordinator"):
            self.budget.reserve(account_id="acct", asset_type="STOCK", strategy_id="alpha",
                amount=10, idempotency_key="legacy", policy_id="P", policy_version="1",
                policy_sha256="a" * 64)

    def test_direct_order_creation_is_closed(self):
        with self.assertRaisesRegex(PermissionError, "RiskControlledOrderCoordinator"):
            self.orders.create_paper_order(reservation_id="r", client_order_id="c",
                instrument="600000.SH", side="BUY", quantity=100)

    def test_legacy_result_envelope_cannot_authenticate_fabricated_exposure_or_unknown_budget(self):
        for scope, key, limit in (("ACCOUNT", "*", 100), ("ASSET", "STOCK", 80), ("STRATEGY", "alpha", 70)):
            self.budget.configure_limit("acct", scope, key, limit)
        for status in ("OPEN", "UNKNOWN"):
            reservation = reserve_uncontrolled_for_test(self.budget, account_id="acct", asset_type="STOCK",
                strategy_id="alpha", amount=10, idempotency_key=f"legacy-result-{status}",
                policy_id="p1", policy_version="1", policy_sha256="a" * 64)
            with self.budget._session() as db:
                db.execute("UPDATE reservations SET status=? WHERE reservation_id=?", (status, reservation.reservation_id))
            reservation = self.budget.get_reservation(reservation.reservation_id)
            policy = RiskPolicySnapshot("p1", "1", "draft", RiskConfig(), None, None, None,
                MappingProxyType({"risk_per_trade": "unapproved"}), "a" * 64)
            # This object is caller-constructible and has no signed/freshness-bound evidence.
            exposure = ExposureSnapshot(True,
                MarketValueExposureLedger(Decimal("0"), (), "b" * 64),
                ConcentrationLedger((), (), (), (), True), (), (), date.today())
            forged = CentralRiskResult(True, exposure, reservation, ())
            self.assertFalse(self.service.verify_result(forged, account_id="acct", policy=policy))

    def test_legacy_central_risk_reservation_facade_is_closed(self):
        with self.assertRaisesRegex(PermissionError, "旧CentralRiskService"):
            self.service.assess_and_reserve(account_id="acct", asset_type="STOCK",
                strategy_id="alpha", risk_amount=10, idempotency_key="legacy",
                policy=None, holdings=(), etf_components={}, security_metadata={},
                as_of=None, stage=None)
        with self.budget._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import datetime, timezone
from decimal import Decimal

from qiyun.simulated_broker import SimulatedBroker, SimulatedMarketFeed, SimulatedQuote


NOW = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)


class SimulatedBrokerTests(unittest.TestCase):
    def setUp(self):
        self.quote = SimulatedQuote("600000", Decimal("10"), NOW, "sim-feed")
        self.feed = SimulatedMarketFeed({"600000": self.quote})
        self.broker = SimulatedBroker(Decimal("10000"), sellable={"600000": 0})

    def test_rejects_real_credentials_and_missing_quotes(self):
        with self.assertRaises(PermissionError):
            SimulatedBroker.reject_real_credentials({"broker_token": "x"})
        with self.assertRaises(KeyError):
            self.feed.get("000001")

    def test_buy_ack_fill_and_cash_position_reconciliation(self):
        order = self.broker.submit(
            order_id="b1", code="600000", side="buy", quantity=100,
            quote=self.feed.get("600000"), submitted_at=NOW,
        )
        self.assertEqual(order.status, "FILLED")
        self.assertEqual(self.broker.acks[-1]["status"], "FILLED")
        matched = self.broker.reconcile(Decimal("9000"), {"600000": 100})
        self.assertTrue(matched["matched"])
        broken = self.broker.reconcile(Decimal("9000"), {"600000": 0})
        self.assertFalse(broken["matched"])

    def test_large_partial_fills_preserve_a_share_lot_size(self):
        self.broker.sellable["600000"] = 1000
        self.broker.fault = "partial"
        order = self.broker.submit(
            order_id="s-large", code="600000", side="sell", quantity=300,
            quote=self.quote, submitted_at=NOW,
        )
        self.assertEqual(order.status, "PARTIAL")
        self.assertEqual(order.filled_quantity, 100)
        self.assertEqual(order.filled_quantity % 100, 0)

    def test_t_plus_one_sell_reject_and_fault_injection(self):
        self.broker.submit(order_id="b1", code="600000", side="buy", quantity=100,
                           quote=self.quote, submitted_at=NOW)
        rejected = self.broker.submit(order_id="s1", code="600000", side="sell", quantity=100,
                                      quote=self.quote, submitted_at=NOW)
        self.assertEqual(rejected.status, "REJECTED")
        self.broker.sellable["600000"] = 100
        self.broker.fault = "partial"
        partial = self.broker.submit(order_id="s2", code="600000", side="sell", quantity=100,
                                     quote=self.quote, submitted_at=NOW)
        self.assertEqual(partial.status, "PARTIAL")
        self.assertEqual(partial.filled_quantity, 50)
        self.broker.fault = "disconnect"
        unknown = self.broker.submit(order_id="s3", code="600000", side="sell", quantity=50,
                                     quote=self.quote, submitted_at=NOW)
        self.assertEqual(unknown.status, "UNKNOWN")
        self.broker.fault = "reject"
        injected = self.broker.submit(order_id="s4", code="600000", side="sell", quantity=50,
                                      quote=self.quote, submitted_at=NOW)
        self.assertEqual(injected.reason, "injected_reject")

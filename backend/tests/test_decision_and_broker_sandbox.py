import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from qiyun.broker_sandbox import RealBrokerSandboxAdapter, SimulatedBrokerSandbox
from qiyun.explainable_decision import decide
from qiyun.news_adapters import collect_from_adapter
from qiyun.news_pipeline import confusion_false_positive_rate, forward_close_return
from qiyun.simulated_broker import SimulatedQuote

TZ = timezone(timedelta(hours=8))


class DecisionPipelineTests(unittest.TestCase):
    def test_decision_records_inputs_and_never_grants_live(self):
        decision = decide(
            code="600000", as_of=datetime(2026, 1, 5, 15, tzinfo=TZ),
            market_regime="risk_on", strategy_score=0.4, news_score=0.1,
            position_shares=0, sellable_shares=0, risk_allowed=True,
            risk_reason="hard limits passed",
        )
        self.assertEqual(decision.action, "RESEARCH_BUY")
        self.assertFalse(decision.live_permission)
        self.assertEqual({item.source for item in decision.contributions},
                         {"market", "strategy", "news", "portfolio", "risk"})
        self.assertIn("NO_LIVE_PERMISSION", decision.risk_checks)
        self.assertEqual(len(decision.transcript_sha256), 64)
        with self.assertRaises(PermissionError):
            decide(
                code="600000", as_of=datetime(2026, 1, 5, 15, tzinfo=TZ),
                market_regime="risk_on", strategy_score=0.4, news_score=0.1,
                position_shares=0, sellable_shares=0, risk_allowed=True,
                risk_reason="ok", requested_live=True,
            )

    def test_negative_news_reduces_only_sellable_long(self):
        blocked = decide(
            code="600000", as_of=datetime(2026, 1, 5, 15, tzinfo=TZ),
            market_regime="neutral", strategy_score=0.2, news_score=-0.5,
            position_shares=100, sellable_shares=0, risk_allowed=True,
            risk_reason="ok",
        )
        self.assertEqual(blocked.action, "HOLD")
        reduce = decide(
            code="600000", as_of=datetime(2026, 1, 6, 15, tzinfo=TZ),
            market_regime="neutral", strategy_score=0.2, news_score=-0.5,
            position_shares=100, sellable_shares=100, risk_allowed=True,
            risk_reason="ok",
        )
        self.assertEqual(reduce.action, "RESEARCH_REDUCE")

    def test_news_ablation_helpers_and_paid_adapters_remain(self):
        rate, reason = confusion_false_positive_rate(false_positives=1, true_negatives=3)
        self.assertEqual(rate, 0.25)
        self.assertIsNone(reason)
        missing, missing_reason = confusion_false_positive_rate(false_positives=0, true_negatives=0)
        self.assertIsNone(missing)
        self.assertEqual(missing_reason, "no_negative_observations")
        self.assertTrue(callable(forward_close_return))
        with self.assertRaises(PermissionError):
            collect_from_adapter("reuters")
        with self.assertRaises(PermissionError):
            collect_from_adapter("sse_announcements")


class BrokerSandboxTests(unittest.TestCase):
    def setUp(self):
        self.sandbox = SimulatedBrokerSandbox(Decimal("100000"), sellable={"600000": 0})
        self.quote = SimulatedQuote("600000", Decimal("10"), datetime(2026, 1, 5, 10, tzinfo=TZ), "fixture")
        self.now = datetime(2026, 1, 5, 10, tzinfo=TZ)

    def test_real_credentials_blocked(self):
        with self.assertRaises(PermissionError):
            RealBrokerSandboxAdapter({"broker_token": "x"})
        with self.assertRaises(PermissionError):
            SimulatedBrokerSandbox.reject_real_credentials({"api_secret": "x"})

    def test_reconnect_duplicate_partial_late_cancel_and_reconcile(self):
        with self.assertRaises(ConnectionError):
            self.sandbox.submit(
                client_order_id="a1", code="600000", side="buy", quantity=100,
                quote=self.quote, submitted_at=self.now,
            )
        self.sandbox.connect()
        self.sandbox.fault = "partial"
        first = self.sandbox.submit(
            client_order_id="a1", code="600000", side="buy", quantity=100,
            quote=self.quote, submitted_at=self.now,
        )
        self.assertEqual(first["status"], "PARTIAL")
        self.assertEqual(first["filled_quantity"], 50)
        duplicate = self.sandbox.submit(
            client_order_id="a1", code="600000", side="buy", quantity=100,
            quote=self.quote, submitted_at=self.now,
        )
        self.assertEqual(duplicate["filled_quantity"], 50)
        self.sandbox.reconnect()
        self.sandbox.fault = "disconnect"
        unknown = self.sandbox.submit(
            client_order_id="a2", code="600000", side="buy", quantity=100,
            quote=self.quote, submitted_at=self.now,
        )
        self.assertEqual(unknown["status"], "UNKNOWN")
        late = self.sandbox.acknowledge_late_fill("a2", 100, Decimal("10"), self.now)
        self.assertEqual(late["status"], "FILLED")
        again = self.sandbox.acknowledge_late_fill("a2", 100, Decimal("10"), self.now)
        self.assertEqual(again["filled_quantity"], 100)
        self.sandbox.fault = None
        self.sandbox.submit(
            client_order_id="a3", code="600000", side="buy", quantity=100,
            quote=self.quote, submitted_at=self.now,
        )
        # Force a cancellable state by recording an ACK-like partial already done.
        self.sandbox._orders["a4"] = {
            "client_order_id": "a4", "status": "ACK", "filled_quantity": 0,
            "quantity": 100, "side": "buy", "code": "600000",
        }
        cancelled = self.sandbox.cancel("a4", self.now)
        self.assertEqual(cancelled["status"], "CANCELLED")
        matched = self.sandbox.reconcile(self.sandbox.cash, self.sandbox.positions)
        self.assertTrue(matched["matched"])
        mismatched = self.sandbox.reconcile(Decimal("1"), self.sandbox.positions)
        self.assertFalse(mismatched["matched"])
        kinds = {item["kind"] for item in self.sandbox.poll_events()}
        self.assertTrue({"CONNECT", "DISCONNECT", "DUPLICATE", "LATE_FILL", "CANCELLED"} <= kinds)

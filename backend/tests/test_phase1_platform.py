import ast
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np

from qiyun.backtest import HistoricalBar
from qiyun.family_verification import verify_eight_families
from qiyun.notification_outbox import NotificationOutbox
from qiyun.paper_broker import PaperBroker, reject_live_order
from qiyun.public_quotes import (
    BlockedHistoricalVendor, PublicQuoteAdapter, detect_quote_defects, failover_quote,
)
from qiyun.signals import sma_crossover_orders
from qiyun.signed_strategy_package import ChinaNodePackageStore, StrategyPackage, sign_package
from qiyun.simulated_broker import SimulatedBroker, SimulatedQuote
from qiyun.strategy_families import generate_family_orders

TZ = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]
START = datetime(2025, 1, 2, 15, tzinfo=timezone.utc)


def _bars(series):
    bars = []
    length = len(next(iter(series.values())))
    for index in range(length):
        stamp = START + timedelta(days=index)
        for code, closes in series.items():
            price = float(closes[index])
            bars.append(HistoricalBar(code, stamp, price, price, "fixture"))
    return bars


class Phase1PlatformTests(unittest.TestCase):
    def test_quote_failover_and_defect_detection(self):
        received = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        exchange = datetime(2026, 12, 31, 9, 59, tzinfo=TZ)

        def bad(_code):
            raise TimeoutError("offline")

        def good(code):
            return {"price": 10.5, "exchange_timestamp": exchange.isoformat()}

        tick = failover_quote(
            [PublicQuoteAdapter("tencent_public_quote", bad),
             PublicQuoteAdapter("sina_public_quote", good)],
            "600000", received,
        )
        self.assertEqual(tick.source, "sina_public_quote")
        self.assertEqual(tick.exchange_timestamp, exchange)
        self.assertEqual(tick.received_timestamp, received)
        defects = detect_quote_defects(
            [tick, tick], now=received + timedelta(minutes=10),
            stale_after=timedelta(minutes=2), expected_codes=("600000", "000001"),
        )
        self.assertIn("600000", defects["duplicate"])
        self.assertIn("600000", defects["stale"])
        self.assertEqual(defects["missing"], ("000001",))
        with self.assertRaises(PermissionError):
            BlockedHistoricalVendor("tushare_historical").fetch_bars("600000")
        with self.assertRaises(RuntimeError):
            PublicQuoteAdapter("eastmoney_public_quote", None)

    def test_signed_package_rejects_bad_cases_and_survives_disconnect(self):
        secret = b"phase1-test-key"
        store = ChinaNodePackageStore({"china-1": secret})
        payload = {"family": "trend_momentum"}
        good = StrategyPackage("pkg-1", 1, "china-1", payload, "")
        good = StrategyPackage("pkg-1", 1, "china-1", payload, sign_package(good, secret))
        store.accept(good)
        self.assertEqual(store.active_while_disconnected().package_id, "pkg-1")
        with self.assertRaises(PermissionError):
            store.accept(StrategyPackage("pkg-2", 2, "china-1", payload, "00" * 32))
        with self.assertRaises(PermissionError):
            store.accept(StrategyPackage("pkg-3", 2, "unknown", payload, "00" * 32))
        tampered = StrategyPackage("pkg-4", 2, "china-1", {"family": "other"}, good.signature)
        with self.assertRaises(PermissionError):
            store.accept(tampered)
        with self.assertRaises(PermissionError):
            store.accept(good)
        rollback = StrategyPackage("pkg-5", 1, "china-1", payload, "")
        rollback = StrategyPackage("pkg-5", 1, "china-1", payload, sign_package(rollback, secret))
        with self.assertRaises(PermissionError):
            store.accept(rollback)
        live = StrategyPackage("pkg-6", 3, "china-1", payload, "00" * 32, live_permission=True)
        with self.assertRaises(PermissionError):
            store.accept(live)

    def test_paper_broker_labels_simulated_and_live_path_is_closed(self):
        broker = PaperBroker(SimulatedBroker(Decimal("100000")))
        quote = SimulatedQuote("600000", Decimal("10"), datetime(2026, 12, 31, 10, tzinfo=TZ), "fixture")
        result = broker.submit_simulated(
            order_id="p1", code="600000", side="buy", quantity=100,
            quote=quote, submitted_at=datetime(2026, 12, 31, 10, tzinfo=TZ),
        )
        self.assertEqual(result["label"], "SIMULATED/PAPER")
        self.assertFalse(result["live_permission"])
        with self.assertRaises(PermissionError):
            reject_live_order()

    def test_outbox_is_durable_unique_and_catch_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = NotificationOutbox(Path(tmp) / "outbox.sqlite")
            now = datetime(2026, 12, 31, 10, tzinfo=TZ)
            first = box.append("n1", now, "signal", "SIMULATED/PAPER signal")
            second = box.append("n2", now, "risk", "PAPER risk alert")
            self.assertEqual([item["seq"] for item in box.after_seq(first)], [second])
            with self.assertRaises(ValueError):
                box.append("n1", now, "signal", "SIMULATED duplicate")
            with self.assertRaises(ValueError):
                box.append("n3", now, "signal", "unlabelled")

    def test_eight_families_differ_and_do_not_match_sma(self):
        rng = np.random.default_rng(11)
        closes = list(10 + np.cumsum(rng.normal(0.01, 0.04, 90)))
        other = list(10 + np.cumsum(rng.normal(0.012, 0.04, 90)))
        single = _bars({"600000": closes, "000001": other})
        pair = _bars({"AAA": closes, "BBB": other})
        bars = {family: single for family in (
            "multi_factor", "machine_learning", "trend_momentum", "volatility",
            "portfolio_optimization", "market_microstructure", "adaptive_reinforcement",
        )}
        bars["statistical_arbitrage"] = pair
        reports = verify_eight_families(bars)
        self.assertFalse(any(item.silent_sma_fallback for item in reports))
        sma = sma_crossover_orders(single, fast_window=5, slow_window=20, quantity=100)
        sma_keys = tuple((item.code, item.signal_at, item.side.value, item.quantity) for item in sma)
        outputs = {}
        for family in (
            "multi_factor", "machine_learning", "trend_momentum", "volatility",
            "portfolio_optimization", "adaptive_reinforcement",
        ):
            orders = generate_family_orders(family, single)
            keys = tuple((item.code, item.signal_at, item.side.value, item.quantity, item.source) for item in orders)
            self.assertNotEqual(
                tuple((item.code, item.signal_at, item.side.value, item.quantity) for item in orders),
                sma_keys,
                family,
            )
            outputs[family] = keys
        self.assertGreater(len(set(outputs.values())), 1)
        with self.assertRaises(ValueError):
            generate_family_orders("market_microstructure", single)

    def test_strategy_risk_research_do_not_import_broker_modules(self):
        forbidden = {"simulated_broker", "broker_sandbox", "paper_broker", "broker_trust"}
        checked = []
        for path in (ROOT / "qiyun").glob("*.py"):
            if path.stem in {
                "strategy", "strategy_families", "algorithm_library", "risk",
                "unified_risk_runtime", "risk_governance", "research",
                "autonomous_research", "research_cycle", "walk_forward",
            }:
                tree = ast.parse(path.read_text(encoding="utf-8"))
                imported = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imported.update(alias.name.split(".")[-1] for alias in node.names)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imported.add(node.module.split(".")[-1])
                self.assertFalse(imported & forbidden, path.name)
                checked.append(path.name)
        self.assertGreaterEqual(len(checked), 8)

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.execution_accounting import PaperExecutionAccounting
from qiyun.exit_intent import ExitIntentStore, INTENT_ACTIVE
from qiyun.ledger import PaperLedger, Side
from qiyun.performance_analytics import evaluate_extended_performance, rank_strategies
from qiyun.runtime_guard import assert_mode_isolation, health_check
from qiyun.simulated_broker import SimulatedBroker, SimulatedQuote
from qiyun.strategy_families import FAMILY_IMPLEMENTATION_STATUS, generate_family_orders
from qiyun.strategy_evolution import StrategyEvolutionRegistry
from qiyun.autonomous_research import run_family_baseline


UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[2]


def pair_bars(count=40):
    bars = []
    start = datetime(2025, 1, 1, 15, tzinfo=UTC)
    for i in range(count):
        stamp = start + timedelta(days=i)
        left = 10 + (i % 7) * 0.2 + i * 0.03
        right = 10 + ((i + 3) % 7) * 0.15 + i * 0.01
        bars.append(HistoricalBar("600000", stamp, left, left, "fixture"))
        bars.append(HistoricalBar("000001", stamp, right, right, "fixture"))
    return bars


class StrategyFamilyImplementationTests(unittest.TestCase):
    def test_all_previously_closed_families_run_on_event_backtester(self):
        bars = pair_bars()
        fees = FeeSchedule(0, 0, 0, 0)
        for family, status in FAMILY_IMPLEMENTATION_STATUS.items():
            with self.subTest(family=family):
                if status == "blocked":
                    with self.assertRaises(ValueError):
                        run_family_baseline(family, bars, fees)
                    continue
                result = run_family_baseline(family, bars, fees)
                self.assertIsInstance(result, float)
                orders = generate_family_orders(family, bars)
                self.assertTrue(all(order.signal_at.tzinfo is not None for order in orders))


class ExecutionAccountingTests(unittest.TestCase):
    def test_signal_intent_order_fill_and_t_plus_one_are_separated(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ExitIntentStore(Path(tmp) / "intent.sqlite")
            ledger = PaperLedger(10000)
            broker = SimulatedBroker(Decimal("10000"))
            engine = PaperExecutionAccounting(ledger=ledger, broker=broker, intent_store=store)
            day1 = datetime(2026, 1, 5, 10, tzinfo=UTC)
            quote = SimulatedQuote("600000", Decimal("10"), day1, "sim")
            buy = engine.submit_signal(
                signal_id="b1", code="600000", side=Side.BUY, quantity=100,
                quote=quote, submitted_at=day1, strategy_id="trend",
            )
            self.assertEqual(buy.status, "FILLED")
            self.assertEqual(buy.position, 100)
            blocked = engine.submit_signal(
                signal_id="s1", code="600000", side=Side.SELL, quantity=100,
                quote=quote, submitted_at=day1, strategy_id="trend",
            )
            self.assertEqual(blocked.status, "BLOCKED")
            self.assertEqual(store.get_intent("s1").status, INTENT_ACTIVE)
            with self.assertRaisesRegex(ValueError, "重复"):
                engine.submit_signal(
                    signal_id="b1", code="600000", side=Side.BUY, quantity=100,
                    quote=quote, submitted_at=day1, strategy_id="trend",
                )
            day2 = datetime(2026, 1, 6, 10, tzinfo=UTC)
            sold = engine.submit_signal(
                signal_id="s2", code="600000", side=Side.SELL, quantity=100,
                quote=SimulatedQuote("600000", Decimal("10"), day2, "sim"),
                submitted_at=day2, strategy_id="trend",
            )
            self.assertEqual(sold.status, "FILLED")
            self.assertEqual(sold.position, 0)

    def test_cancelling_order_keeps_exit_intent_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ExitIntentStore(Path(tmp) / "intent.sqlite")
            now = datetime(2026, 1, 5, 10, tzinfo=UTC)
            store.create_intent(
                intent_id="exit-1", account_id="paper", instrument="600000",
                strategy_id="trend", exit_reason="stop", quantity=100,
                created_at=now, source_order_id="exit-1",
            )
            store.submit_order(
                intent_id="exit-1", order_id="ord-1", quantity=100,
                submitted_at=now, session_date=now.date(),
            )
            engine = PaperExecutionAccounting(
                ledger=PaperLedger(10000), broker=SimulatedBroker(Decimal("10000")),
                intent_store=store,
            )
            status = engine.cancel_exchange_order("ord-1", occurred_at=now)
            self.assertEqual(status, INTENT_ACTIVE)
            recovered = engine.recover(recovered_at=now)
            self.assertEqual(recovered[0].intent_id, "exit-1")


class PerformanceAnalyticsTests(unittest.TestCase):
    def test_ranking_uses_risk_adjusted_score_not_total_return_alone(self):
        dates = [date(2026, 1, day) for day in range(1, 8)]
        smooth = [100, 101, 102, 103, 104, 105, 106]
        jumpy = [100, 120, 90, 130, 80, 140, 150]
        a = evaluate_extended_performance(
            dates, smooth, initial_equity=100, trade_pnls=[1, 1, -0.5],
            turnover=0.2, total_costs=1, total_slippage=0.5,
            exposures=[0.4] * 7, regime="neutral", out_of_sample=True,
        )
        b = evaluate_extended_performance(
            dates, jumpy, initial_equity=100, trade_pnls=[20, -30, 40],
            turnover=1.5, total_costs=8, total_slippage=3,
            exposures=[0.9] * 7, regime="risk_off", out_of_sample=True,
        )
        mixed = [100, 102, 101, 103, 102, 104, 105]
        c = evaluate_extended_performance(
            dates, mixed, initial_equity=100, trade_pnls=[2, -1, 2],
            turnover=0.2, total_costs=1, total_slippage=0.5,
            exposures=[0.4] * 7, regime="neutral", out_of_sample=True,
        )
        self.assertIsNotNone(c.sortino)
        self.assertGreater(b.total_return, a.total_return)
        ranks = rank_strategies([a, b])
        self.assertEqual(ranks[0], 1)
        self.assertNotEqual(a.ranking_score, a.total_return)


class RuntimeGuardTests(unittest.TestCase):
    def test_paper_rejects_live_credentials_and_live_mode(self):
        with self.assertRaises(PermissionError):
            assert_mode_isolation("paper", {"broker_token": "x"})
        with self.assertRaises(PermissionError):
            assert_mode_isolation("paper", {"broker_endpoint": "https://live-broker.example"})
        with self.assertRaises(PermissionError):
            assert_mode_isolation("live")
        report = health_check(mode="paper", data_ok=False)
        self.assertFalse(report.ok)
        self.assertIn("DATA_UNRELIABLE", report.alerts)
        mobile = (ROOT / "docs" / "MOBILE_FREE_DEPLOYMENT.md").read_text(encoding="utf-8")
        self.assertIn("GitHub Pages", mobile)


class StrategyEvolutionTests(unittest.TestCase):
    def test_degraded_paper_strategy_is_paused_and_live_grant_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = StrategyEvolutionRegistry(Path(tmp) / "evo.sqlite")
            now = datetime(2026, 1, 5, tzinfo=UTC)
            registry.register("alpha", "1.0.0", {"fast": 5}, now)
            paper = registry.admit_paper("alpha", "1.0.0", now)
            self.assertTrue(paper.paper_trading)
            self.assertFalse(paper.live_permission)
            paused = registry.monitor(
                "alpha", "1.0.0", recent_sharpe=0.1, baseline_sharpe=1.0,
                recent_drawdown=0.1, max_drawdown=0.2, recorded_at=now,
            )
            self.assertEqual(paused.status, "PAUSED")
            self.assertFalse(paused.paper_trading)
            with self.assertRaises(PermissionError):
                registry.grant_live("alpha", "1.0.0")

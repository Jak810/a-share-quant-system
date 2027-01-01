import json
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.backtest import FeeSchedule
from qiyun.china_node import run_china_node_day
from qiyun.exit_intent import (
    EVENT_ORDER_BLOCKED, EVENT_ORDER_CANCELLED, EVENT_ORDER_REJECTED,
    EVENT_RECOVERED, ExitIntentStore, INTENT_ACTIVE, ORDER_BLOCKED,
    ORDER_FILLED, ORDER_REJECTED,
)
from qiyun.family_verification import verify_family
from qiyun.ledger import Fill, Side
from qiyun.market_rules import (
    classify_ashare_session, etf_settlement_t_plus, is_exchange_open,
    resolve_instrument_rule, validate_order_quantity, validate_price_limit,
)
from qiyun.paper_account_store import SQLitePaperAccount
from qiyun.public_quotes import PublicQuoteAdapter, failover_quote
from qiyun.signals import sma_crossover_orders
from qiyun.signed_strategy_package import ChinaNodePackageStore, StrategyPackage, sign_package
from qiyun.strategy_families import generate_family_orders
from qiyun.backtest import HistoricalBar

TZ = timezone(timedelta(hours=8))
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parents[1]


def ts(day, hour=10):
    return datetime(2026, 1, day, hour, 0, tzinfo=TZ)


class MarketRuleGapTests(unittest.TestCase):
    def test_etf_t0_limits_lots_and_closing_auction(self):
        self.assertEqual(etf_settlement_t_plus("bond"), 0)
        self.assertEqual(etf_settlement_t_plus("gold"), 0)
        self.assertEqual(etf_settlement_t_plus("money"), 0)
        self.assertEqual(etf_settlement_t_plus("cross_border"), 0)
        self.assertEqual(etf_settlement_t_plus("equity"), 1)
        with self.assertRaises(ValueError):
            etf_settlement_t_plus("unknown")
        etf = resolve_instrument_rule(
            code="511010.SH", board="ETF", is_etf=True, is_st=False,
            as_of=date(2026, 7, 6), source="sse-2026", explicit_t_plus=0,
            explicit_limit_pct=0.10,
        )
        self.assertEqual(etf.t_plus, 0)
        self.assertEqual(etf.limit_pct, 0.10)
        with self.assertRaisesRegex(ValueError, "ETF涨跌幅"):
            resolve_instrument_rule(
                code="511010.SH", board="ETF", is_etf=True, is_st=False,
                as_of=date(2026, 7, 6), source="sse-2026", explicit_t_plus=0,
            )
        self.assertEqual(etf.lot_size, 100)
        validate_order_quantity(100, etf, side="buy")
        with self.assertRaises(ValueError):
            validate_order_quantity(50, etf, side="buy")
        wide = resolve_instrument_rule(
            code="588000.SH", board="ETF", is_etf=True, is_st=False,
            as_of=date(2026, 7, 6), source="sse-2026",
            explicit_t_plus=1, explicit_limit_pct=0.20,
        )
        self.assertEqual(wide.limit_pct, 0.20)
        self.assertEqual(
            classify_ashare_session(14, 58, exchange="SZSE", is_etf=True, as_of=date(2026, 7, 6)),
            "closing_auction",
        )

    def test_new_listing_no_limit_and_2027_holidays(self):
        fresh = resolve_instrument_rule(
            code="688999.SH", board="STAR", is_etf=False, is_st=False,
            as_of=date(2026, 7, 6), source="sse-2026", no_price_limit=True,
        )
        self.assertIsNone(fresh.limit_pct)
        with self.assertRaises(ValueError):
            validate_price_limit(100.0, 10.0, fresh)
        self.assertFalse(is_exchange_open(date(2027, 1, 1)))
        self.assertFalse(is_exchange_open(date(2027, 1, 3)))
        self.assertFalse(is_exchange_open(date(2027, 2, 5)))
        self.assertFalse(is_exchange_open(date(2027, 2, 14)))
        self.assertTrue(is_exchange_open(date(2027, 1, 4)))
        self.assertTrue(is_exchange_open(date(2027, 2, 15)))


class QuotePipelineTests(unittest.TestCase):
    def test_recorded_fixtures_failover_without_network(self):
        tencent = json.loads((FIXTURES / "quotes_tencent.json").read_text())
        sina = json.loads((FIXTURES / "quotes_sina.json").read_text())

        def fail(_code):
            raise TimeoutError("recorded fixture unavailable")

        received = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        tick = failover_quote(
            [
                PublicQuoteAdapter("tencent_public_quote", fail),
                PublicQuoteAdapter("sina_public_quote", lambda code: sina),
            ],
            "600000", received,
        )
        self.assertEqual(tick.source, "sina_public_quote")
        self.assertEqual(tick.price, 10.26)
        primary = PublicQuoteAdapter("tencent_public_quote", lambda code: tencent).fetch("600000", received)
        self.assertEqual(primary.price, 10.25)


class AdversarialAccountingTests(unittest.TestCase):
    def test_exit_intent_survives_suspension_t1_reject_cancel_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "exit.sqlite"
            store = ExitIntentStore(path)
            store.create_intent(
                intent_id="exit-gap", account_id="paper", instrument="600000",
                strategy_id="risk", exit_reason="risk_exit", quantity=200,
                created_at=ts(2), source_order_id="exit-gap",
            )
            self.assertEqual(store.eligible_retry_quantity(
                intent_id="exit-gap", sellable_quantity=0, suspended=False,
                limit_down=False, session_open=True,
            ), 0)
            self.assertEqual(store.eligible_retry_quantity(
                intent_id="exit-gap", sellable_quantity=200, suspended=True,
                limit_down=False, session_open=True,
            ), 0)
            self.assertEqual(store.eligible_retry_quantity(
                intent_id="exit-gap", sellable_quantity=200, suspended=False,
                limit_down=True, session_open=True,
            ), 0)
            store.submit_order(
                intent_id="exit-gap", order_id="rej", quantity=200,
                submitted_at=ts(2), session_date=date(2026, 1, 2),
            )
            store.record_order_outcome(
                order_id="rej", status=ORDER_REJECTED, occurred_at=ts(2, 11),
                reason="exchange_reject",
            )
            store.submit_order(
                intent_id="exit-gap", order_id="can", quantity=200,
                submitted_at=ts(3), session_date=date(2026, 1, 3),
            )
            store.cancel_order(
                order_id="can", occurred_at=ts(3, 11), reason="user_cancel",
                authority="exchange_or_simulator",
            )
            store.submit_order(
                intent_id="exit-gap", order_id="blk", quantity=200,
                submitted_at=ts(4), session_date=date(2026, 1, 4),
            )
            store.record_order_outcome(
                order_id="blk", status=ORDER_BLOCKED, occurred_at=ts(4, 11),
                reason="limit_down_or_suspension",
            )
            restarted = ExitIntentStore(path)
            active = restarted.recover_active_intents(recovered_at=ts(4, 12))
            self.assertEqual(active[0].status, INTENT_ACTIVE)
            self.assertEqual(active[0].remaining_quantity, 200)
            events = [item.event_type for item in restarted.list_audit("exit-gap")]
            self.assertIn(EVENT_ORDER_REJECTED, events)
            self.assertIn(EVENT_ORDER_CANCELLED, events)
            self.assertIn(EVENT_ORDER_BLOCKED, events)
            self.assertIn(EVENT_RECOVERED, events)

    def test_replayed_fill_id_and_concurrent_session_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.sqlite"
            store = SQLitePaperAccount(path)
            store.create_account("paper-main", 100000.0)
            day = date(2026, 1, 5)
            fill = Fill("buy-1", "600000.SH", Side.BUY, 100, 10.0, 5.0, ts(5), "SIMULATED/PAPER")
            kwargs = dict(
                data_source="fixture", data_sha256="a" * 64,
                calendar_source="fixture", calendar_sha256="b" * 64,
            )
            first = store.apply_session("paper-main", day, (fill,), {"600000.SH": 10.0}, **kwargs)
            replay = store.apply_session("paper-main", day, (fill,), {"600000.SH": 10.0}, **kwargs)
            self.assertTrue(replay.idempotent_replay)
            self.assertEqual(replay.snapshot.positions, first.snapshot.positions)
            errors = []

            def writer():
                try:
                    SQLitePaperAccount(path).apply_session(
                        "paper-main", day, (fill,), {"600000.SH": 10.0}, **kwargs,
                    )
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=writer) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            self.assertEqual(store.session_count("paper-main"), 1)
            self.assertEqual(store.latest_snapshot("paper-main")[1].positions, {"600000.SH": 100})

    def test_sell_fees_include_stamp_duty_and_transfer_fee(self):
        fees = FeeSchedule(
            commission_rate=0.0003, minimum_commission=5.0,
            sell_tax_rate=0.0005, transfer_rate=0.00001,
        )
        buy = fees.calculate(Side.BUY, 100, 10.0)
        sell = fees.calculate(Side.SELL, 100, 10.0)
        self.assertAlmostEqual(buy, 5.0 + 1000 * 0.00001)
        self.assertAlmostEqual(sell, 5.0 + 1000 * 0.0005 + 1000 * 0.00001)
        self.assertGreater(sell, buy)

    def test_families_do_not_silently_emit_sma_orders(self):
        bars = []
        start = datetime(2025, 1, 2, 15, tzinfo=timezone.utc)
        for index in range(40):
            price = 10 + index * 0.05
            bars.append(HistoricalBar("600000", start + timedelta(days=index), price, price, "fixture"))
            bars.append(HistoricalBar("000001", start + timedelta(days=index), price * 0.98, price * 0.98, "fixture"))
        sma = sma_crossover_orders(bars, fast_window=5, slow_window=20, quantity=100)
        sma_keys = tuple((item.signal_at, item.side.value, item.quantity) for item in sma)
        for family in ("multi_factor", "machine_learning", "volatility", "portfolio_optimization"):
            orders = generate_family_orders(family, bars)
            keys = tuple((item.signal_at, item.side.value, item.quantity) for item in orders)
            self.assertNotEqual(keys, sma_keys, family)
            report = verify_family(family, bars)
            self.assertFalse(report.silent_sma_fallback)


class ChinaNodeIndependenceTests(unittest.TestCase):
    def test_full_day_runs_offline_and_survives_restart(self):
        secret = b"phase1-test-key"
        store = ChinaNodePackageStore({"china-1": secret})
        unsigned = StrategyPackage("pkg-day", 1, "china-1", {"family": "trend_momentum"}, "")
        store.accept(StrategyPackage(
            "pkg-day", 1, "china-1", {"family": "trend_momentum"},
            sign_package(unsigned, secret),
        ))
        sina = json.loads((FIXTURES / "quotes_sina.json").read_text())
        adapters = [PublicQuoteAdapter("sina_public_quote", lambda code: sina)]
        now = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = run_china_node_day(
                root=root, session_date=date(2026, 12, 31), adapters=adapters,
                packages=store, code="600000", now=now,
            )
            self.assertEqual(first.phases, (
                "opening_auction", "morning_continuous", "closing_auction", "post_close_fixed_price",
            ))
            self.assertEqual(first.positions, {"600000": 100})
            self.assertFalse(first.live_permission)
            restarted = run_china_node_day(
                root=root, session_date=date(2026, 12, 31), adapters=adapters,
                packages=store, code="600000", now=now,
            )
            self.assertEqual(restarted.cash, first.cash)
            self.assertEqual(restarted.positions, first.positions)
            self.assertEqual(store.active_while_disconnected().package_id, "pkg-day")

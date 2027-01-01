import unittest
from datetime import date, datetime, timedelta, timezone

import numpy as np

from qiyun.algorithm_library import (
    OrderBookLevel, OrderBookSnapshot, capital_flow_scores, value_scores,
)
from qiyun.backtest import HistoricalBar
from qiyun.family_verification import verify_eight_families, verify_family
from qiyun.fundamental_pit import (
    AkShareCapitalFlowAdapter, AkShareFundamentalAdapter, CapitalFlowRecord,
    FundamentalRecord, LicensedFundamentalVendor, PointInTimeFundamentalStore,
)
from qiyun.microstructure_research import (
    AuctionPrint, Level2FeedAdapter, auction_imbalance, research_microstructure,
)
from qiyun.orderflow import TradeTick
from qiyun.strategy_families import generate_family_orders, volatility_risk_premium_orders

TZ = timezone(timedelta(hours=8))
START = datetime(2025, 1, 2, 15, tzinfo=timezone.utc)


class FakeFrame:
    def __init__(self, rows):
        self.rows = rows

    def iterrows(self):
        return iter(enumerate(self.rows))


def _bars(series):
    bars = []
    length = len(next(iter(series.values())))
    for index in range(length):
        stamp = START + timedelta(days=index)
        for code, closes in series.items():
            price = float(closes[index])
            bars.append(HistoricalBar(code, stamp, price, price, "fixture"))
    return bars


class FundamentalPitTests(unittest.TestCase):
    def test_announcement_availability_hides_future_statements(self):
        store = PointInTimeFundamentalStore()
        store.add_fundamental(FundamentalRecord(
            "600000", date(2025, 12, 31), date(2026, 3, 20),
            datetime(2026, 3, 20, 18, tzinfo=TZ), "fixture",
            earnings_yield=0.08, book_to_price=0.7, roe=0.12, leverage=0.4,
            earnings_growth=0.05, revenue_growth=0.04,
        ))
        before = store.fundamentals_as_of(datetime(2026, 3, 20, 10, tzinfo=TZ))
        self.assertEqual(before, {})
        after = store.fundamentals_as_of(datetime(2026, 3, 21, 10, tzinfo=TZ))
        self.assertEqual(after["600000"].earnings_yield, 0.08)
        store.add_fundamental(FundamentalRecord(
            "000001", date(2025, 12, 31), date(2026, 3, 20),
            datetime(2026, 3, 20, 18, tzinfo=TZ), "fixture",
            earnings_yield=0.04, book_to_price=0.5,
        ))
        scored = value_scores(store.fundamentals_as_of(datetime(2026, 3, 21, 10, tzinfo=TZ)))
        self.assertEqual(set(scored), {"600000", "000001"})

    def test_report_period_cannot_precede_availability_rules(self):
        with self.assertRaises(ValueError):
            FundamentalRecord(
                "600000", date(2025, 12, 31), date(2025, 12, 1),
                datetime(2026, 3, 20, 18, tzinfo=TZ), "fixture", earnings_yield=0.1,
            )
        with self.assertRaises(ValueError):
            FundamentalRecord(
                "600000", date(2025, 12, 31), date(2026, 3, 20),
                datetime(2026, 3, 19, 18, tzinfo=TZ), "fixture", earnings_yield=0.1,
            )

    def test_capital_flow_point_in_time(self):
        store = PointInTimeFundamentalStore()
        store.add_capital_flow(CapitalFlowRecord(
            "600000", date(2026, 1, 5), datetime(2026, 1, 5, 16, tzinfo=TZ),
            1_000_000, 20_000_000, "fixture",
        ))
        self.assertEqual(store.capital_flow_as_of(datetime(2026, 1, 5, 15, tzinfo=TZ)), {})
        store.add_capital_flow(CapitalFlowRecord(
            "000001", date(2026, 1, 5), datetime(2026, 1, 5, 16, tzinfo=TZ),
            -500_000, 20_000_000, "fixture",
        ))
        flows = store.capital_flow_as_of(datetime(2026, 1, 5, 17, tzinfo=TZ))
        scores = capital_flow_scores(flows)
        self.assertGreater(scores["600000"], scores["000001"])

    def test_licensed_and_akshare_adapters_fail_closed_without_contract(self):
        with self.assertRaises(PermissionError):
            LicensedFundamentalVendor().fetch_statements(("600000",))
        with self.assertRaises(ValueError):
            AkShareFundamentalAdapter(object(), None)
        with self.assertRaises(TypeError):
            AkShareFundamentalAdapter(object(), lambda code, day: datetime(2026, 1, 1, tzinfo=TZ))

        class Fake:
            def stock_financial_abstract(self, symbol):
                return FakeFrame([{
                    "报告期": "2025-12-31", "公告日期": "2026-03-20",
                    "盈利收益率": 0.08, "账面市值比": 0.6, "净资产收益率": 0.1,
                    "资产负债率": 0.5, "净利润增长率": 0.02, "营业收入增长率": 0.03,
                }])

            def stock_individual_fund_flow(self, stock):
                return FakeFrame([{"日期": "2026-01-05", "主力净流入": 1000, "成交额": 5000}])

        records = AkShareFundamentalAdapter(
            Fake(), lambda code, day: datetime(2026, 3, 20, 18, tzinfo=TZ),
        ).fetch_records("600000")
        self.assertEqual(records[0].announcement_date, date(2026, 3, 20))
        flows = AkShareCapitalFlowAdapter(
            Fake(), lambda code, day: datetime(2026, 1, 5, 16, tzinfo=TZ),
        ).fetch_records("600000")
        self.assertEqual(flows[0].net_inflow, 1000)


class FamilyAndMicrostructureTests(unittest.TestCase):
    def test_eight_families_are_independent_and_microstructure_fails_closed(self):
        rng = np.random.default_rng(7)
        closes = list(10 + np.cumsum(rng.normal(0.01, 0.05, 80)))
        pair_right = list(10 + np.cumsum(rng.normal(0.01, 0.05, 80)))
        single = _bars({"600000": closes, "000001": [c * 1.01 for c in closes]})
        pair = _bars({"AAA": closes, "BBB": pair_right})
        bars = {family: single for family in (
            "multi_factor", "machine_learning", "trend_momentum", "volatility",
            "portfolio_optimization", "market_microstructure", "adaptive_reinforcement",
        )}
        bars["statistical_arbitrage"] = pair
        reports = verify_eight_families(bars)
        by_family = {item.family: item for item in reports}
        self.assertEqual(by_family["statistical_arbitrage"].status, "approximation")
        self.assertEqual(by_family["market_microstructure"].status, "blocked_on_data")
        self.assertIsNotNone(by_family["market_microstructure"].error)
        self.assertFalse(any(item.silent_sma_fallback for item in reports))
        with self.assertRaises(ValueError):
            generate_family_orders("market_microstructure", single)
        with self.assertRaises(ValueError):
            volatility_risk_premium_orders(single)

    def test_microstructure_uses_contracts_and_blocks_missing_l2(self):
        feed = Level2FeedAdapter()
        with self.assertRaises(PermissionError):
            feed.fetch_book("600000")
        with self.assertRaises(PermissionError):
            feed.fetch_ticks("600000")
        empty = research_microstructure("600000")
        self.assertEqual(len(empty.blocked), 5)
        self.assertFalse(empty.live_permission)
        auction = AuctionPrint(
            "600000", datetime(2026, 1, 5, 9, 20, tzinfo=TZ),
            10.0, 1000, 400, 100, "fixture",
        )
        self.assertGreater(auction_imbalance((auction,)), 0)
        book = OrderBookSnapshot(
            "600000",
            (OrderBookLevel(10.0, 500),),
            (OrderBookLevel(10.1, 200),),
            "fixture",
        )
        ticks = (
            TradeTick(datetime(2026, 1, 5, 10, 0, tzinfo=TZ), 10.0, 1000, "BUY", "fixture"),
            TradeTick(datetime(2026, 1, 5, 10, 1, tzinfo=TZ), 10.0, 400, "SELL", "fixture"),
        )
        report = research_microstructure(
            "600000", auction_prints=(auction,), book=book, ticks=ticks,
            amount=20_000_000, volumes=(100, 200, 150, 400),
        )
        self.assertEqual(report.blocked, ())
        self.assertIsNotNone(report.order_book_imbalance)
        with self.assertRaises(ValueError):
            AuctionPrint(
                "600000", datetime(2026, 1, 5, 10, 0, tzinfo=TZ),
                10.0, 1000, 1, 1, "fixture",
            )

    def test_unknown_family_does_not_fall_back(self):
        bars = _bars({"600000": [10 + i * 0.01 for i in range(40)]})
        with self.assertRaises(ValueError):
            verify_family("not_a_family", bars)

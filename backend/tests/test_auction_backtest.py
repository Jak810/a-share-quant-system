import unittest
from datetime import date, datetime, timedelta, timezone

from qiyun.auction import (
    AuctionAllocation, AuctionObservation, AuctionPhase, Exchange,
    standard_cn_session_spec,
)
from qiyun.auction_backtest import CALL_AUCTION_EVIDENCE, AuctionFillEvidence
from qiyun.backtest import BacktestOrder, EventBacktester, FeeSchedule, HistoricalBar
from qiyun.ledger import Side
from qiyun.plan_backtest import PlanBacktester
from qiyun.sizing import size_long_quantity
from qiyun.models import RiskConfig

from test_plan_backtest import next_bar, rising_history


CHINA = timezone(timedelta(hours=8))
UTC = timezone.utc


def evidence(order_id, day, qty=100, price=10.0, matched=None):
    session = date(2026, 1, day)
    uncross = datetime(2026, 1, day, 9, 25, tzinfo=CHINA)
    matched = qty if matched is None else matched
    observation = AuctionObservation(
        Exchange.SSE, AuctionPhase.OPENING, session, uncross,
        uncross + timedelta(seconds=1), "auction_feed",
        price if matched else None, matched,
    )
    allocation = AuctionAllocation(
        order_id, qty, price if qty else None, "order_allocation_feed",
        uncross + timedelta(seconds=1),
    )
    submitted_at = datetime(2026, 1, day, 9, 19, tzinfo=CHINA)
    return AuctionFillEvidence(
        order_id, session, observation, allocation, Exchange.SSE, price, submitted_at,
    )


class AuctionBacktestIntegrationTests(unittest.TestCase):
    def test_event_backtester_requires_per_order_evidence_and_does_not_use_open(self):
        bars = [
            HistoricalBar("600000.SH", datetime(2026, 1, 1, 15, tzinfo=UTC), 10, 10, "test"),
            HistoricalBar("600000.SH", datetime(2026, 1, 2, 15, tzinfo=UTC), 11, 11, "test"),
        ]
        orders = [BacktestOrder("b1", "600000.SH", Side.BUY, 100,
                                datetime(2026, 1, 1, 15, tzinfo=UTC), "test")]
        engine = EventBacktester(100000, FeeSchedule(0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, "逐订单分配证据"):
            engine.run(bars, orders, execution_model=CALL_AUCTION_EVIDENCE)
        spec = standard_cn_session_spec(
            Exchange.SSE, version="fixture-session-v1", effective_from=date(2026, 1, 1),
        )
        report = engine.run(
            bars, orders, execution_model=CALL_AUCTION_EVIDENCE,
            auction_evidence=[evidence("b1", 2, price=10.5)],
            session_specs={("600000.SH", date(2026, 1, 2)): spec},
        )
        self.assertEqual(report.execution_model, CALL_AUCTION_EVIDENCE)
        self.assertEqual(report.trades[0].price, 10.5)
        self.assertNotEqual(report.trades[0].price, 11)

    def test_missing_evidence_for_scheduled_order_fails_closed(self):
        bars = [
            HistoricalBar("600000.SH", datetime(2026, 1, 1, 15, tzinfo=UTC), 10, 10, "test"),
            HistoricalBar("600000.SH", datetime(2026, 1, 2, 15, tzinfo=UTC), 11, 11, "test"),
        ]
        orders = [BacktestOrder("b1", "600000.SH", Side.BUY, 100,
                                datetime(2026, 1, 1, 15, tzinfo=UTC), "test")]
        with self.assertRaisesRegex(ValueError, "缺少订单"):
            EventBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
                bars, orders, execution_model=CALL_AUCTION_EVIDENCE,
                auction_evidence=[evidence("other", 2)],
            )

    def test_plan_backtester_auction_mode_fails_closed_without_evidence(self):
        history = rising_history()
        engine = PlanBacktester(200000, FeeSchedule(0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, "逐订单分配证据"):
            engine.run(
                [*history, next_bar(61, open_=10.6, high=10.7, low=10.5, close=10.6)],
                execution_model=CALL_AUCTION_EVIDENCE,
            )


    def test_actual_submission_time_and_explicit_session_spec_are_mandatory(self):
        bars = [
            HistoricalBar("600000.SH", datetime(2026, 1, 1, 15, tzinfo=UTC), 10, 10, "test"),
            HistoricalBar("600000.SH", datetime(2026, 1, 2, 15, tzinfo=UTC), 11, 11, "test"),
        ]
        orders = [BacktestOrder("b1", "600000.SH", Side.BUY, 100,
                                datetime(2026, 1, 1, 15, tzinfo=UTC), "test")]
        engine = EventBacktester(100000, FeeSchedule(0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, "显式SessionSpec"):
            engine.run(bars, orders, execution_model=CALL_AUCTION_EVIDENCE,
                       auction_evidence=[evidence("b1", 2)])
        with self.assertRaisesRegex(ValueError, "不得晚于撮合时间"):
            AuctionFillEvidence(
                "late", date(2026, 1, 2),
                AuctionObservation(Exchange.SSE, AuctionPhase.OPENING, date(2026, 1, 2),
                    datetime(2026, 1, 2, 9, 25, tzinfo=CHINA),
                    datetime(2026, 1, 2, 9, 25, 1, tzinfo=CHINA),
                    "auction_feed", 10.0, 100),
                AuctionAllocation("late", 100, 10.0, "allocation_feed",
                    datetime(2026, 1, 2, 9, 25, 1, tzinfo=CHINA)),
                Exchange.SSE, 10.0, datetime(2026, 1, 2, 9, 26, tzinfo=CHINA),
            )

    def test_risk_sizer_returns_whole_lots_under_hard_caps(self):
        qty = size_long_quantity(
            cash=100000, equity=100000, price=10, stop_distance_pct=0.05,
            fees=FeeSchedule(0, 0, 0, 0), risk_config=RiskConfig(),
        )
        self.assertGreaterEqual(qty, 100)
        self.assertEqual(qty % 100, 0)
        self.assertLessEqual(qty * 10, 100000 * 0.25)

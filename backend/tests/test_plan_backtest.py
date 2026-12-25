import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.plan_backtest import PlanBar, PlanBacktester, run_plan_walk_forward
from qiyun.strategy import build_plan


UTC = timezone.utc


def dt(day):
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=day)


def rising_history(count=61):
    return [
        PlanBar("600000", dt(i), 10 + i * 0.01, 10.1 + i * 0.01,
                9.9 + i * 0.01, 10 + i * 0.01, "test-feed")
        for i in range(count)
    ]


def plan_for(bars):
    rows = [
        {"open": b.open, "high": b.high, "low": b.low, "close": b.close, "volume": 0}
        for b in bars
    ]
    return build_plan("600000", rows, bars[-1].close)


def next_bar(day, *, open_, high, low, close, **flags):
    return PlanBar("600000", dt(day), open_, high, low, close, "test-feed", **flags)


class PlanBacktesterTests(unittest.TestCase):
    def setUp(self):
        self.engine = PlanBacktester(100000, FeeSchedule(0, 0, 0, 0))

    def test_requires_complete_ohlc_bar_type(self):
        with self.assertRaises(TypeError):
            self.engine.run([HistoricalBar("600000", dt(0), 10, 10, "feed")])

    def test_plan_created_on_close_cannot_fill_same_session(self):
        bars = rising_history()
        report = self.engine.run(bars)
        self.assertEqual(report.trades, ())
        self.assertTrue(report.pending_entry)

    def test_limit_entry_uses_intraday_low_and_respects_t_plus_one_stop(self):
        history = rising_history()
        plan = plan_for(history)
        entry = min(x.price for x in plan.entries if x.kind == "limit" and x.actionable)
        entry_bar = next_bar(61, open_=entry, high=entry + 0.08,
                             low=plan.stop - 0.01, close=entry + 0.03)
        stop_bar = next_bar(62, open_=plan.stop - 0.02, high=plan.stop + 0.01,
                            low=plan.stop - 0.03, close=plan.stop - 0.02, limit_down=True)
        retry_bar = next_bar(63, open_=plan.stop - 0.05, high=plan.stop,
                             low=plan.stop - 0.08, close=plan.stop - 0.06)
        report = self.engine.run([*history, entry_bar, stop_bar, retry_bar])
        self.assertEqual([t.side.value for t in report.trades], ["buy", "sell"])
        self.assertEqual(report.trades[0].executed_at, entry_bar.timestamp)
        self.assertEqual(report.trades[1].executed_at, retry_bar.timestamp)
        self.assertIn(("t_plus_one_stop_triggered", 1), report.rejected)
        self.assertIn(("stop_exit_blocked", 1), report.rejected)
        self.assertEqual(report.final_positions, ())


    def test_opening_gap_through_structural_stop_rejects_entry(self):
        history = rising_history()
        plan = plan_for(history)
        entry = min(x.price for x in plan.entries if x.kind == "limit" and x.actionable)
        gap_bar = next_bar(61, open_=plan.stop - 0.02, high=entry,
                           low=plan.stop - 0.05, close=plan.stop - 0.03)
        report = self.engine.run([*history, gap_bar])
        self.assertFalse(any(t.side.value == "buy" for t in report.trades))
        self.assertIn(("entry_gap_below_stop", 1), report.rejected)
        self.assertEqual(report.final_positions, ())

    def test_same_day_stop_and_target_uses_conservative_stop_first(self):
        history = rising_history()
        plan = plan_for(history)
        entry = min(x.price for x in plan.entries if x.kind == "limit" and x.actionable)
        entry_bar = next_bar(61, open_=entry, high=entry + 0.05,
                             low=entry - 0.01, close=entry)
        conflict = next_bar(62, open_=plan.stop, high=plan.targets[0] + 0.1,
                            low=plan.stop - 0.05, close=plan.targets[0])
        report = self.engine.run([*history, entry_bar, conflict])
        self.assertEqual([t.side.value for t in report.trades], ["buy", "sell"])
        self.assertIn("stop", report.trades[-1].trade_id)
        self.assertEqual(report.final_positions, ())

    def test_target_limit_uses_intraday_high_and_partial_exit(self):
        history = rising_history()
        plan = plan_for(history)
        entry = min(x.price for x in plan.entries if x.kind == "limit" and x.actionable)
        entry_bar = next_bar(61, open_=entry, high=entry + 0.05,
                             low=entry - 0.01, close=entry)
        target_bar = next_bar(62, open_=plan.targets[0] - 0.05,
                              high=plan.targets[0] + 0.02,
                              low=entry, close=plan.targets[0])
        report = self.engine.run([*history, entry_bar, target_bar])
        self.assertEqual(report.trades[0].side.value, "buy")
        self.assertEqual(report.trades[1].side.value, "sell")
        self.assertIn("target-1", report.trades[1].trade_id)
        self.assertGreater(report.trades[1].quantity, 0)
        self.assertGreater(dict(report.final_positions).get("600000", 0), 0)

    def test_limit_up_blocks_entry_and_limit_down_retries_stop(self):
        history = rising_history()
        plan = plan_for(history)
        entry = min(x.price for x in plan.entries if x.kind == "limit" and x.actionable)
        blocked_entry = next_bar(61, open_=entry, high=entry + 0.1,
                                 low=entry - 0.1, close=entry, limit_up=True)
        report = self.engine.run([*history, blocked_entry])
        self.assertEqual(report.trades, ())
        self.assertIn(("limit_up_entry", 1), report.rejected)

        entry_bar = next_bar(61, open_=entry, high=entry + 0.05,
                             low=entry - 0.01, close=entry)
        blocked_stop = next_bar(62, open_=plan.stop, high=plan.stop + 0.02,
                                low=plan.stop - 0.05, close=plan.stop,
                                limit_down=True)
        retry = next_bar(63, open_=plan.stop - 0.1, high=plan.stop,
                         low=plan.stop - 0.12, close=plan.stop - 0.1)
        retried = self.engine.run([*history, entry_bar, blocked_stop, retry])
        self.assertEqual([t.side.value for t in retried.trades], ["buy", "sell"])
        self.assertEqual(retried.trades[-1].executed_at, retry.timestamp)
        self.assertIn(("stop_exit_blocked", 1), retried.rejected)


    def test_walk_forward_returns_independent_left_closed_right_open_periods(self):
        bars = rising_history(91)
        result = run_plan_walk_forward(
            bars,
            train_end=bars[70].timestamp.date(),
            validation_end=bars[80].timestamp.date(),
            test_end=bars[90].timestamp.date(),
            initial_cash=100000,
            fees=FeeSchedule(0, 0, 0, 0),
        )
        self.assertTrue(result.train.equity_curve)
        self.assertTrue(result.validation.equity_curve)
        self.assertTrue(result.test.equity_curve)
        train_dates = [day for day, _ in result.train.equity_curve]
        validation_dates = [day for day, _ in result.validation.equity_curve]
        test_dates = [day for day, _ in result.test.equity_curve]
        self.assertLess(max(train_dates), min(validation_dates))
        self.assertLess(max(validation_dates), min(test_dates))
        self.assertEqual(max(train_dates), bars[69].timestamp.date())
        self.assertEqual(min(validation_dates), bars[70].timestamp.date())
        self.assertEqual(min(test_dates), bars[80].timestamp.date())

    def test_invalid_ohlc_and_duplicate_dates_rejected(self):
        with self.assertRaises(ValueError):
            PlanBar("600000", dt(0), 10, 9, 8, 10, "feed")
        bars = rising_history()
        with self.assertRaises(ValueError):
            self.engine.run([*bars, bars[-1]])


    def test_fee_module_reexports_canonical_fee_book(self):
        from qiyun.backtest import FeeScheduleBook as EventFeeScheduleBook
        from qiyun.fees import FeeScheduleBook as PlanFeeScheduleBook
        self.assertIs(PlanFeeScheduleBook, EventFeeScheduleBook)


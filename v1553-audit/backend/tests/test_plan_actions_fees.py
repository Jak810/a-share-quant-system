import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.backtest import FeeSchedule
from qiyun.fees import FeeScheduleBook
from qiyun.plan_backtest import PlanBar, PlanBacktester, PlanCorporateAction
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


def entry_fixture():
    history = rising_history()
    rows = [
        {"open": bar.open, "high": bar.high, "low": bar.low,
         "close": bar.close, "volume": 0}
        for bar in history
    ]
    plan = build_plan("600000", rows, history[-1].close)
    entry = min(item.price for item in plan.entries
                if item.kind == "limit" and item.actionable)
    entry_bar = PlanBar("600000", dt(61), entry, entry + 0.05,
                        entry - 0.01, entry, "test-feed")
    return history, plan, entry_bar


class PlanCorporateActionTests(unittest.TestCase):
    def test_split_dividend_adjusts_held_position_and_tracks_receivable(self):
        history, plan, entry_bar = entry_fixture()
        previous_close = entry_bar.close
        factor = 0.5 * (previous_close - 0.10) / previous_close
        ex_open = previous_close * factor
        ex_bar = PlanBar(
            "600000", dt(62), ex_open, ex_open * 1.01,
            ex_open * 0.99, ex_open, "test-feed",
        )
        next_bar = PlanBar(
            "600000", dt(63), ex_open, ex_open * 1.01,
            ex_open * 0.99, ex_open, "test-feed",
        )
        action = PlanCorporateAction(
            "corp-1", "600000", dt(62).date(), 2, 1,
            0.10, 0.10, dt(64).date(), "verified-actions-vendor",
        )
        report = PlanBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
            [*history, entry_bar, ex_bar, next_bar],
            corporate_actions=(action,),
        )
        self.assertEqual(len(report.final_positions), 1)
        post_split_quantity = report.final_positions[0][1]
        self.assertGreater(post_split_quantity, 0)
        self.assertEqual(post_split_quantity % 200, 0)
        pre_split_quantity = report.trades[0].quantity
        expected_dividend = pre_split_quantity * 0.10 * 0.90
        self.assertAlmostEqual(report.dividend_income, expected_dividend)
        self.assertAlmostEqual(report.dividend_receivable, expected_dividend)
        self.assertGreater(report.final_asset, 0)

    def test_dividend_receivable_becomes_cash_on_payable_date(self):
        history, _, entry_bar = entry_fixture()
        previous_close = entry_bar.close
        factor = 0.5 * (previous_close - 0.10) / previous_close
        ex_open = previous_close * factor
        ex_bar = PlanBar("600000", dt(62), ex_open, ex_open * 1.01,
                         ex_open * 0.99, ex_open, "test-feed")
        pay_bar = PlanBar("600000", dt(64), ex_open, ex_open * 1.01,
                          ex_open * 0.99, ex_open, "test-feed")
        action = PlanCorporateAction(
            "corp-pay", "600000", dt(62).date(), 2, 1,
            0.10, 0.10, dt(64).date(), "verified-actions-vendor",
        )
        report = PlanBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
            [*history, entry_bar, ex_bar, pay_bar],
            corporate_actions=(action,),
        )
        self.assertGreater(report.dividend_income, 0)
        self.assertEqual(report.dividend_receivable, 0)

    def test_same_day_dividend_payable_is_settled_without_receivable(self):
        history, _, entry_bar = entry_fixture()
        factor = (entry_bar.close - 0.10) / entry_bar.close
        ex_open = entry_bar.close * factor
        ex_bar = PlanBar("600000", dt(62), ex_open, ex_open * 1.01,
                         ex_open * 0.99, ex_open, "test-feed")
        action = PlanCorporateAction(
            "corp-same-day", "600000", dt(62).date(), 1, 1,
            0.10, 0.10, dt(62).date(), "verified-actions-vendor",
        )
        report = PlanBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
            [*history, entry_bar, ex_bar],
            corporate_actions=(action,),
        )
        self.assertGreater(report.dividend_income, 0)
        self.assertEqual(report.dividend_receivable, 0)

    def test_duplicate_or_missing_action_session_is_rejected(self):
        history, _, entry_bar = entry_fixture()
        action = PlanCorporateAction(
            "corp-a", "600000", dt(62).date(), 1, 1,
            0, 0, dt(62).date(), "source",
        )
        bars = [*history, entry_bar]
        with self.assertRaisesRegex(ValueError, "必须存在唯一对应行情"):
            PlanBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
                bars, corporate_actions=(action,),
            )
        ex_bar = PlanBar("600000", dt(62), entry_bar.close, entry_bar.close + 0.1,
                         entry_bar.close - 0.1, entry_bar.close, "test-feed")
        with self.assertRaisesRegex(ValueError, "重复公司行为"):
            PlanBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
                [*bars, ex_bar], corporate_actions=(action, action),
            )

    def test_fractional_split_fails_closed(self):
        history, _, entry_bar = entry_fixture()
        ex_bar = PlanBar("600000", dt(62), entry_bar.close, entry_bar.close + 0.1,
                         entry_bar.close - 0.1, entry_bar.close, "test-feed")
        action = PlanCorporateAction(
            "corp-fraction", "600000", dt(62).date(), 1, 3,
            0, 0, dt(62).date(), "source",
        )
        with self.assertRaisesRegex(ValueError, "碎股"):
            PlanBacktester(100000, FeeSchedule(0, 0, 0, 0)).run(
                [*history, entry_bar, ex_bar], corporate_actions=(action,),
            )


class PlanEffectiveFeeTests(unittest.TestCase):
    def _book(self, path):
        path.write_text(json.dumps({
            "schedules": [
                {
                    "effective_from": "2026-01-01",
                    "effective_to": "2026-03-03",
                    "commission_rate": 0.0001,
                    "minimum_commission_cny": 0,
                    "stamp_duty_sell_rate": 0,
                    "transfer_fee_rate": 0,
                    "slippage_bps": 0,
                },
                {
                    "effective_from": "2026-03-04",
                    "effective_to": "2026-12-31",
                    "commission_rate": 0.001,
                    "minimum_commission_cny": 0,
                    "stamp_duty_sell_rate": 0.005,
                    "transfer_fee_rate": 0,
                    "slippage_bps": 0,
                },
            ]
        }), encoding="utf-8")
        return FeeScheduleBook.from_json(path)

    def test_fee_book_selects_effective_schedule_and_rejects_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = self._book(Path(tmp) / "fees.json")
            self.assertEqual(book.for_date(date(2026, 3, 3)).commission_rate, 0.0001)
            self.assertEqual(book.for_date(date(2026, 3, 4)).commission_rate, 0.001)
            with self.assertRaisesRegex(ValueError, "没有生效费率"):
                book.for_date(date(2027, 1, 1))

    def test_plan_engine_preflights_fee_coverage_for_every_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "partial-fees.json"
            path.write_text(json.dumps({
                "schedules": [{
                    "effective_from": "2026-03-03",
                    "effective_to": "2026-03-04",
                    "commission_rate": 0.001,
                    "minimum_commission_cny": 0,
                    "stamp_duty_sell_rate": 0.001,
                    "transfer_fee_rate": 0,
                    "slippage_bps": 0,
                }]
            }), encoding="utf-8")
            book = FeeScheduleBook.from_json(path)
            with self.assertRaisesRegex(ValueError, "没有生效费率"):
                PlanBacktester(100000, book).run(rising_history())

    def test_plan_engine_uses_fee_schedule_at_each_fill_date(self):
        history, plan, entry_bar = entry_fixture()
        target_bar = PlanBar(
            "600000", dt(62), plan.targets[0] - 0.05,
            plan.targets[0] + 0.02, entry_bar.close - 0.01,
            plan.targets[0], "test-feed",
        )
        with tempfile.TemporaryDirectory() as tmp:
            book = self._book(Path(tmp) / "fees.json")
            report = PlanBacktester(100000, book).run(
                [*history, entry_bar, target_bar],
            )
        self.assertEqual(report.trades[0].executed_at.date(), date(2026, 3, 3))
        self.assertEqual(report.trades[1].executed_at.date(), date(2026, 3, 4))
        buy_gross = report.trades[0].quantity * report.trades[0].price
        sell_gross = report.trades[1].quantity * report.trades[1].price
        self.assertAlmostEqual(report.trades[0].fees, buy_gross * 0.0001)
        self.assertAlmostEqual(report.trades[1].fees, sell_gross * 0.006)


if __name__ == "__main__":
    unittest.main()

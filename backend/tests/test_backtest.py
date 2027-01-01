import unittest
import json
import tempfile
import sys
from pathlib import Path
from datetime import date, datetime, timezone
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qiyun.backtest import (BacktestCorporateAction, BacktestOrder, EventBacktester,
                            FeeSchedule, FeeScheduleBook, HistoricalBar,
                            chronological_split, walk_forward_splits)
from qiyun.ledger import Side

UTC = timezone.utc

def dt(day, hour=15):
    return datetime(2026, 1, day, hour, 0, tzinfo=UTC)

def bar(day, open_=10, close=10, **kw):
    return HistoricalBar("600000", dt(day), open_, close, "test-feed", **kw)

def order(oid, side, day, qty=100, hour=15):
    return BacktestOrder(oid, "600000", side, qty, dt(day, hour), "test-signal")

class BacktestTests(unittest.TestCase):
    def setUp(self):
        self.engine = EventBacktester(100000, FeeSchedule(0.001, 5, 0.0005, 0))

    def test_signal_never_fills_on_same_session_even_if_timestamp_is_earlier(self):
        # Daily bar timestamps represent completed bars; 10:00 signal cannot
        # be filled at that same session's 09:30 open.
        report = self.engine.run([bar(1)], [order("b1", Side.BUY, 1, hour=10)])
        self.assertEqual(report.trade_count, 0)
        self.assertEqual(report.rejected_orders["no_future_session"], 1)
        report = self.engine.run([bar(1), bar(2, 11, 11)], [order("b1", Side.BUY, 1, hour=16)])
        self.assertEqual(report.trade_count, 1)
        self.assertEqual(report.trades[0].executed_at, dt(2))

    def test_limit_up_buy_is_rejected(self):
        report = self.engine.run([bar(1), bar(2, limit_up=True)], [order("b1", Side.BUY, 1)])
        self.assertEqual(report.rejected_orders["limit_up_buy_blocked"], 1)
        self.assertEqual(report.trade_count, 0)

    def test_limit_down_sell_is_rejected(self):
        bars = [bar(1), bar(2), bar(3, limit_down=True)]
        orders = [order("b1", Side.BUY, 1), order("s1", Side.SELL, 2)]
        report = self.engine.run(bars, orders)
        self.assertEqual(report.rejected_orders["limit_down_sell_blocked"], 1)

    def test_blocked_sell_retries_until_next_tradable_session(self):
        # Buy 100 shares, signal a sell, hit a limit-down session, then
        # recover automatically on the next tradable session without a new signal.
        bars = [
            bar(1, 10, 10),
            bar(2, 10, 10),
            bar(3, 9, 9, limit_down=True),
            bar(4, 8.5, 8.5),
            bar(5, 8, 8),
        ]
        orders = [
            order("b1", Side.BUY, 1),
            order("s1", Side.SELL, 2),
        ]
        report = self.engine.run(bars, orders)
        self.assertEqual(report.trade_count, 2)
        self.assertEqual(report.rejected_orders["limit_down_sell_blocked"], 1)
        self.assertEqual(report.trades[0].side, Side.BUY)
        self.assertEqual(report.trades[1].side, Side.SELL)
        self.assertEqual(report.trades[1].order_id, "s1")
        self.assertEqual(report.trades[1].executed_at, dt(4))
        self.assertNotIn("sell_pending_at_end", report.rejected_orders)
        self.assertEqual(report.closed_trade_count, 1)

    def test_sell_retries_across_consecutive_limit_down_and_suspension(self):
        bars = [
            bar(1), bar(2),
            bar(3, limit_down=True),
            bar(4, limit_down=True),
            bar(5, suspended=True),
            bar(6, 8, 8),
        ]
        orders = [order("b1", Side.BUY, 1), order("s1", Side.SELL, 2)]
        report = self.engine.run(bars, orders)
        self.assertEqual(report.trade_count, 2)
        self.assertEqual(report.rejected_orders["limit_down_sell_blocked"], 2)
        self.assertEqual(report.rejected_orders["suspended"], 1)
        self.assertEqual(report.trades[-1].order_id, "s1")
        self.assertEqual(report.trades[-1].executed_at, dt(6))
        self.assertEqual(report.closed_trade_count, 1)
        self.assertNotIn("sell_pending_at_end", report.rejected_orders)

    def test_blocked_sell_remains_explicitly_pending_when_history_ends(self):
        bars = [bar(1), bar(2), bar(3, limit_down=True)]
        orders = [order("b1", Side.BUY, 1), order("s1", Side.SELL, 2)]
        report = self.engine.run(bars, orders)
        self.assertEqual(report.rejected_orders["limit_down_sell_blocked"], 1)
        self.assertEqual(report.rejected_orders["sell_pending_at_end"], 1)
        self.assertEqual(report.trade_count, 1)

    def test_suspension_rejects_fill(self):
        report = self.engine.run([bar(1), bar(2, suspended=True)], [order("b1", Side.BUY, 1)])
        self.assertEqual(report.rejected_orders["suspended"], 1)

    def test_t_plus_one_blocks_same_day_sell(self):
        # Both signals schedule on day 2's open; buy is applied first, sell is rejected.
        orders = [order("b1", Side.BUY, 1), order("s1", Side.SELL, 1)]
        report = self.engine.run([bar(1), bar(2)], orders)
        self.assertEqual(report.trade_count, 1)
        self.assertEqual(report.rejected_orders["t_plus_one"], 1)

    def test_t_plus_one_sell_retries_on_next_session(self):
        # Buy and sell are both signalled on day 1. The day-2 sell is blocked
        # by T+1, retained, and filled on day 3 without another signal.
        orders = [order("b1", Side.BUY, 1), order("s1", Side.SELL, 1)]
        report = self.engine.run([bar(1), bar(2), bar(3)], orders)
        self.assertEqual(report.trade_count, 2)
        self.assertEqual(report.rejected_orders["t_plus_one"], 1)
        self.assertEqual(report.trades[-1].order_id, "s1")
        self.assertEqual(report.trades[-1].executed_at, dt(3))
        self.assertEqual(report.closed_trade_count, 1)
        self.assertNotIn("sell_pending_at_end", report.rejected_orders)

    def test_same_session_sell_is_t_plus_one_regardless_of_input_order(self):
        # A sell listed before the buy must not be dropped as insufficient
        # holdings; same-session buys are applied first, then T+1 blocks the sell.
        orders = [order("s1", Side.SELL, 1), order("b1", Side.BUY, 1)]
        report = self.engine.run([bar(1), bar(2), bar(3)], orders)
        self.assertEqual(report.trade_count, 2)
        self.assertEqual(report.trades[0].side, Side.BUY)
        self.assertEqual(report.trades[1].side, Side.SELL)
        self.assertEqual(report.trades[1].order_id, "s1")
        self.assertEqual(report.trades[1].executed_at, dt(3))
        self.assertEqual(report.rejected_orders["t_plus_one"], 1)
        self.assertNotIn("sell_pending_at_end", report.rejected_orders)

    def test_duplicate_sell_intents_cannot_create_duplicate_exit_fills(self):
        # Two distinct sell IDs target the same 100-share position. Exactly
        # one may close it; the other is terminally rejected, never retried.
        orders = [
            order("b1", Side.BUY, 1),
            order("s1", Side.SELL, 2),
            order("s2", Side.SELL, 2),
        ]
        report = self.engine.run([bar(1), bar(2), bar(3), bar(4)], orders)
        sells = [trade for trade in report.trades if trade.side == Side.SELL]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].order_id, "s1")
        self.assertEqual(sells[0].quantity, 100)
        self.assertEqual(report.rejected_orders["insufficient_position"], 1)
        self.assertNotIn("sell_pending_at_end", report.rejected_orders)
        self.assertEqual(report.closed_trade_count, 1)

    def test_t_plus_one_waits_until_all_requested_shares_are_sellable(self):
        # Two 100-share lots are bought on the same session. On the next
        # session neither is sellable; one session later only the first lot
        # is sellable; the 200-share exit must wait for both lots.
        orders = [
            order("b1", Side.BUY, 1),
            order("b2", Side.BUY, 2),
            order("s1", Side.SELL, 2, qty=200),
        ]
        report = self.engine.run([bar(1), bar(2), bar(3), bar(4)], orders)
        self.assertEqual(report.trade_count, 3)
        self.assertEqual(report.rejected_orders["t_plus_one"], 1)
        self.assertEqual(report.trades[-1].order_id, "s1")
        self.assertEqual(report.trades[-1].quantity, 200)
        self.assertEqual(report.trades[-1].executed_at, dt(4))
        self.assertNotIn("sell_pending_at_end", report.rejected_orders)
        self.assertEqual(report.closed_trade_count, 1)

    def test_fees_reduce_final_asset(self):
        bars = [bar(1), bar(2, 10, 10), bar(3, 11, 11), bar(4, 11, 11)]
        orders = [order("b1", Side.BUY, 1), order("s1", Side.SELL, 3)]
        report = self.engine.run(bars, orders)
        self.assertEqual(report.trade_count, 2)
        self.assertGreater(report.total_fees, 0)
        self.assertLess(report.final_asset, 100100)
        self.assertEqual(report.win_rate, 1.0)
        self.assertEqual(report.closed_trade_count, 1)
        self.assertGreater(report.realized_pnl, 0)

    def test_duplicate_order_ids_rejected(self):
        orders = [order("same", Side.BUY, 1), order("same", Side.BUY, 1)]
        with self.assertRaises(ValueError):
            self.engine.run([bar(1), bar(2)], orders)

    def test_unknown_symbol_and_missing_future_session_are_counted(self):
        unknown = BacktestOrder("u1", "000001", Side.BUY, 100, dt(1), "signal")
        stale = BacktestOrder("s1", "600000", Side.BUY, 100, dt(2), "signal")
        report = self.engine.run([bar(1), bar(2)], [unknown, stale])
        self.assertEqual(report.rejected_orders["no_market_data"], 1)
        self.assertEqual(report.rejected_orders["no_future_session"], 1)
        self.assertEqual(report.trade_count, 0)

    def test_daily_equity_curve_records_once_per_session(self):
        bars = [
            HistoricalBar("600000", dt(1), 10, 10, "feed"),
            HistoricalBar("000001", dt(1), 20, 20, "feed"),
            HistoricalBar("600000", dt(2), 10, 11, "feed"),
            HistoricalBar("000001", dt(2), 20, 19, "feed"),
        ]
        report = self.engine.run(bars, [])
        self.assertEqual(len(report.equity_curve), 2)
        self.assertEqual([d for d, _ in report.equity_curve], [dt(1).date(), dt(2).date()])

    def test_slippage_is_applied_adversely_and_reported(self):
        engine = EventBacktester(100000, FeeSchedule(0, 0, 0, 0, slippage_bps=10))
        report = engine.run([bar(1), bar(2, 10, 10)], [order("b1", Side.BUY, 1)])
        self.assertAlmostEqual(report.trades[0].price, 10.01)
        self.assertAlmostEqual(report.total_slippage_cost, 1.0)
        self.assertLess(report.final_asset, 100000)

    def test_invalid_slippage_rejected(self):
        with self.assertRaises(ValueError):
            FeeSchedule(0, 0, 0, 0, slippage_bps=10000)

    def test_invalid_prices_and_lot_size_rejected(self):
        with self.assertRaises(ValueError):
            HistoricalBar("600000", dt(1), 0, 10, "feed")
        with self.assertRaises(ValueError):
            order("bad", Side.BUY, 1, qty=150)

    def test_chronological_split_has_no_shuffle_or_overlap(self):
        times = [dt(i) for i in range(1, 11)]
        train, validation, test = chronological_split(times, .6, .2)
        self.assertEqual(len(train), 6)
        self.assertEqual(len(validation), 2)
        self.assertEqual(len(test), 2)
        self.assertLess(max(train), min(validation))
        self.assertLess(max(validation), min(test))

    def test_walk_forward_folds_are_chronological_and_disjoint(self):
        times = [dt(i) for i in range(1, 13)]
        folds = walk_forward_splits(times, train_size=4, validation_size=2,
                                    test_size=2, step_size=2)
        self.assertEqual(len(folds), 3)
        for fold in folds:
            self.assertLess(max(fold.train), min(fold.validation))
            self.assertLess(max(fold.validation), min(fold.test))
        self.assertEqual(len(folds[1].train), 6)  # expanding training window

    def test_walk_forward_rejects_insufficient_history(self):
        with self.assertRaises(ValueError):
            walk_forward_splits([dt(1), dt(2)], 2, 1, 1)

    def test_split_rejects_bad_ratios_and_naive_timestamps(self):
        with self.assertRaises(ValueError):
            chronological_split([dt(1), dt(2), dt(3)], .8, .3)
        with self.assertRaises(ValueError):
            chronological_split([datetime(2026, 1, i) for i in (1, 2, 3)])


class CorporateActionBacktestTests(unittest.TestCase):
    def test_bonus_issue_and_cash_dividend_preserve_economic_value(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [
            bar(1, 10, 10),
            bar(2, 10, 10),
            bar(3, 4.75, 4.75),
            bar(4, 4.75, 4.75),
        ]
        orders = [order("buy-1", Side.BUY, 1, qty=1000)]
        actions = [BacktestCorporateAction(
            action_id="corp-2026-01", code="600000",
            effective_date=dt(3).date(), split_numerator=2,
            split_denominator=1, cash_dividend_per_share=0.5,
            withholding_rate=0, payable_date=dt(4).date(),
            source="verified-corporate-action-feed",
        )]
        report = engine.run(bars, orders, corporate_actions=actions)

        self.assertEqual(report.trade_count, 1)
        self.assertAlmostEqual(report.final_asset, 10000)
        self.assertAlmostEqual(report.equity_curve[1][1], 10000)
        self.assertAlmostEqual(report.equity_curve[2][1], 10000)
        self.assertAlmostEqual(report.equity_curve[3][1], 10000)

    def test_dividend_receivable_is_not_spendable_before_payable_date(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3, 9.5, 9.5), bar(4, 9.5, 9.5)]
        actions = [BacktestCorporateAction(
            action_id="div-1", code="600000",
            effective_date=dt(3).date(), split_numerator=1,
            split_denominator=1, cash_dividend_per_share=0.5,
            withholding_rate=0, payable_date=dt(4).date(),
            source="verified-corporate-action-feed",
        )]
        # A second buy on the ex-date must not spend the unpaid receivable.
        orders = [
            order("buy-1", Side.BUY, 1, qty=1000),
            order("buy-2", Side.BUY, 2, qty=100),
        ]
        report = engine.run(bars, orders, corporate_actions=actions)
        self.assertEqual(report.rejected_orders.get("insufficient_cash"), 1)
        self.assertEqual(report.trades[0].quantity, 1000)

    def test_new_shares_are_not_entitled_to_pre_ex_date_dividend(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(20000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3, 9.5, 9.5), bar(4, 9.5, 9.5)]
        actions = [BacktestCorporateAction(
            action_id="div-2", code="600000",
            effective_date=dt(3).date(), split_numerator=1,
            split_denominator=1, cash_dividend_per_share=0.5,
            withholding_rate=0, payable_date=dt(4).date(),
            source="verified-corporate-action-feed",
        )]
        orders = [
            order("buy-before", Side.BUY, 1, qty=1000),
            order("buy-ex-date", Side.BUY, 2, qty=100),
        ]
        report = engine.run(bars, orders, corporate_actions=actions)
        # Only the 1,000 shares held before the ex-date receive the dividend.
        self.assertAlmostEqual(report.final_asset, 20000)
        self.assertEqual(report.trade_count, 2)

    def test_fractional_post_action_lot_is_rejected(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(2000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3)]
        actions = [BacktestCorporateAction(
            action_id="fractional", code="600000",
            effective_date=dt(3).date(), split_numerator=1,
            split_denominator=3, cash_dividend_per_share=0,
            withholding_rate=0, payable_date=dt(3).date(),
            source="verified-corporate-action-feed",
        )]
        orders = [order("buy-101", Side.BUY, 1, qty=100)]
        with self.assertRaisesRegex(ValueError, "fractional"):
            engine.run(bars, orders, corporate_actions=actions)

    def test_duplicate_or_missing_effective_session_corporate_action_rejected(self):
        from qiyun.backtest import BacktestCorporateAction

        action = BacktestCorporateAction(
            action_id="duplicate", code="600000",
            effective_date=dt(3).date(), split_numerator=1,
            split_denominator=1, cash_dividend_per_share=0,
            withholding_rate=0, payable_date=dt(3).date(),
            source="verified-corporate-action-feed",
        )
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            engine.run([bar(1), bar(2), bar(3)], [], corporate_actions=[action, action])
        with self.assertRaisesRegex(ValueError, "effective date"):
            engine.run([bar(1), bar(2)], [], corporate_actions=[action])


    def test_pending_sell_quantity_is_rescaled_on_ex_date(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(1000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1, 10, 10), bar(2, 10, 10),
                bar(3, 5, 5), bar(4, 5, 5)]
        orders = [
            order("buy-before", Side.BUY, 1, qty=100),
            order("sell-pending", Side.SELL, 2, qty=100),
        ]
        action = BacktestCorporateAction(
            "split-pending-sell", "600000", dt(3).date(), 2, 1,
            0, 0, dt(3).date(), "verified-source",
        )
        report = engine.run(bars, orders, corporate_actions=(action,))
        self.assertEqual(report.trade_count, 2)
        self.assertEqual(report.trades[-1].order_id, "sell-pending")
        self.assertEqual(report.trades[-1].quantity, 200)
        self.assertEqual(report.closed_trade_count, 1)
        self.assertAlmostEqual(report.final_asset, 1000)

    def test_pending_buy_quantity_is_rescaled_on_ex_date(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(1000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1, 10, 10), bar(2, 10, 10),
                bar(3, 5, 5), bar(4, 5, 5)]
        orders = [order("buy-pending", Side.BUY, 2, qty=100)]
        action = BacktestCorporateAction(
            "split-pending-buy", "600000", dt(3).date(), 2, 1,
            0, 0, dt(3).date(), "verified-source",
        )
        report = engine.run(bars, orders, corporate_actions=(action,))
        self.assertEqual(report.trade_count, 1)
        self.assertEqual(report.trades[0].order_id, "buy-pending")
        self.assertEqual(report.trades[0].quantity, 200)
        self.assertAlmostEqual(report.final_asset, 1000)

    def test_sell_after_split_closes_adjusted_lot_and_reports_trade(self):
        from qiyun.backtest import BacktestCorporateAction

        engine = EventBacktester(1000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1, 10, 10), bar(2, 10, 10),
                bar(3, 5, 5), bar(4, 5, 5)]
        orders = [
            order("buy-before-split", Side.BUY, 1, qty=100),
            order("sell-after-split", Side.SELL, 3, qty=200),
        ]
        actions = [BacktestCorporateAction(
            action_id="split-sell", code="600000",
            effective_date=dt(3).date(), split_numerator=2,
            split_denominator=1, cash_dividend_per_share=0,
            withholding_rate=0, payable_date=dt(3).date(),
            source="verified-corporate-action-feed",
        )]
        report = engine.run(bars, orders, corporate_actions=actions)
        self.assertEqual(report.trade_count, 2)
        self.assertEqual(report.closed_trade_count, 1)
        self.assertAlmostEqual(report.final_asset, 1000)

    def test_dividend_entitlement_is_realized_when_sold_before_payable_date(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3, 9.6, 9.6), bar(4, 9.6, 9.6)]
        action = BacktestCorporateAction(
            "div-before-payable", "600000", dt(3).date(), 1, 1,
            0.5, 0.0, date(2026, 1, 10), "verified-source",
        )
        orders = [
            order("buy-entitled", Side.BUY, 1, qty=100),
            order("sell-entitled", Side.SELL, 2, qty=100),
        ]
        report = engine.run(bars, orders, [action])
        self.assertEqual(report.closed_trade_count, 1)
        self.assertAlmostEqual(report.realized_pnl, 10.0)
        self.assertEqual(report.win_rate, 1.0)
        self.assertEqual(report.profit_factor, float("inf"))
        # The receivable remains an asset at the end even though it is unpaid.
        self.assertAlmostEqual(report.final_asset, 10010.0)

    def test_dividend_is_allocated_across_partial_exit_tranches_once(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3, 9.6, 9.6), bar(4, 9.6, 9.6)]
        action = BacktestCorporateAction(
            "div-partial-exits", "600000", dt(3).date(), 1, 1,
            0.5, 0.0, dt(4).date(), "verified-source",
        )
        orders = [
            order("buy-200", Side.BUY, 1, qty=200),
            order("sell-first-100", Side.SELL, 2, qty=100),
            order("sell-second-100", Side.SELL, 3, qty=100),
        ]
        report = engine.run(bars, orders, [action])
        self.assertEqual(report.closed_trade_count, 2)
        self.assertAlmostEqual(report.realized_pnl, 20.0)
        self.assertEqual(report.win_rate, 1.0)
        self.assertEqual(report.profit_factor, float("inf"))
        self.assertAlmostEqual(report.final_asset, 10020.0)

    def test_dividend_entitlement_survives_bonus_share_adjustment(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1, 10, 10), bar(2, 10, 10),
                bar(3, 4.75, 4.75), bar(4, 4.8, 4.8)]
        action = BacktestCorporateAction(
            "dividend-plus-split", "600000", dt(3).date(), 2, 1,
            0.5, 0.0, date(2026, 1, 10), "verified-source",
        )
        orders = [
            order("buy-before-actions", Side.BUY, 1, qty=1000),
            order("sell-after-actions", Side.SELL, 3, qty=2000),
        ]
        report = engine.run(bars, orders, [action])
        self.assertEqual(report.closed_trade_count, 1)
        self.assertAlmostEqual(report.realized_pnl, 100.0)
        self.assertEqual(report.win_rate, 1.0)
        self.assertEqual(report.profit_factor, float("inf"))
        self.assertAlmostEqual(report.final_asset, 10100.0)

    def test_buy_on_ex_date_receives_no_dividend_entitlement(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3, 9.6, 9.6), bar(4, 9.2, 9.2)]
        action = BacktestCorporateAction(
            "div-no-ex-date-buyer", "600000", dt(3).date(), 1, 1,
            0.5, 0.0, dt(4).date(), "verified-source",
        )
        orders = [
            order("buy-on-ex-date", Side.BUY, 2, qty=100),
            order("sell-after-ex-date", Side.SELL, 3, qty=100),
        ]
        report = engine.run(bars, orders, [action])
        self.assertEqual(report.closed_trade_count, 1)
        self.assertAlmostEqual(report.realized_pnl, -40.0)
        self.assertEqual(report.win_rate, 0.0)
        self.assertEqual(report.profit_factor, 0.0)


    def test_dividend_multiple_entry_lots_partial_exits_and_withholding_reconcile(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [
            bar(1, 10, 10), bar(2, 10, 10), bar(3, 8, 8),
            bar(4, 9, 9), bar(5, 9, 9),
        ]
        action = BacktestCorporateAction(
            "div-multiple-lots-withholding", "600000", dt(4).date(), 1, 1,
            0.5, 0.2, date(2026, 1, 10), "verified-source",
        )
        orders = [
            order("lot-one", Side.BUY, 1, qty=100),
            order("lot-two", Side.BUY, 2, qty=100),
            order("exit-lot-one", Side.SELL, 3, qty=100),
            order("exit-lot-two", Side.SELL, 4, qty=100),
        ]
        report = engine.run(bars, orders, [action])
        # Each 100-share lot earns 40 CNY net dividend; FIFO exits realize
        # -100 + 40 and +100 + 40 respectively.
        self.assertEqual(report.closed_trade_count, 2)
        self.assertAlmostEqual(report.realized_pnl, 80.0)
        self.assertEqual(report.win_rate, 0.5)
        self.assertAlmostEqual(report.profit_factor, 140.0 / 60.0)
        self.assertAlmostEqual(report.final_asset, 10080.0)

    def test_unpaid_dividend_on_open_position_is_receivable_not_closed_pnl(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3, 9.5, 9.5)]
        action = BacktestCorporateAction(
            "div-open-position-unpaid", "600000", dt(3).date(), 1, 1,
            0.5, 0.0, date(2026, 1, 10), "verified-source",
        )
        report = engine.run(bars, [order("buy-open", Side.BUY, 1)], [action])
        self.assertEqual(report.closed_trade_count, 0)
        self.assertAlmostEqual(report.realized_pnl, 0.0)
        self.assertAlmostEqual(report.final_asset, 10000.0)
        self.assertAlmostEqual(report.equity_curve[-1][1], 10000.0)

    def test_zero_dividend_action_does_not_create_realized_profit(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        bars = [bar(1), bar(2), bar(3), bar(4)]
        action = BacktestCorporateAction(
            "zero-dividend", "600000", dt(3).date(), 1, 1,
            0.0, 0.2, dt(4).date(), "verified-source",
        )
        orders = [
            order("buy-zero-dividend", Side.BUY, 1),
            order("sell-zero-dividend", Side.SELL, 2),
        ]
        report = engine.run(bars, orders, [action])
        self.assertEqual(report.closed_trade_count, 1)
        self.assertAlmostEqual(report.realized_pnl, 0.0)
        self.assertEqual(report.win_rate, 0.0)
        self.assertEqual(report.profit_factor, 0.0)
        self.assertAlmostEqual(report.final_asset, 10000.0)


class EffectiveDatedFeeScheduleTests(unittest.TestCase):
    def _load(self, schedules):
        from qiyun.backtest import FeeScheduleBook

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fees.json"
            path.write_text(json.dumps({"schedules": schedules}), encoding="utf-8")
            return FeeScheduleBook.from_json(path)

    @staticmethod
    def _entry(start, end, *, tax="0", transfer="0", commission="0"):
        return {
            "effective_from": start,
            "effective_to": end,
            "commission_rate": commission,
            "minimum_commission_cny": "0",
            "stamp_duty_sell_rate": tax,
            "transfer_fee_rate": transfer,
            "slippage_bps": "0",
        }

    def test_selects_fee_schedule_by_execution_date(self):
        book = self._load([
            self._entry("2026-01-01", "2026-01-02", tax="0.0005"),
            self._entry("2026-01-03", None, tax="0.001"),
        ])
        self.assertEqual(book.for_date(dt(2).date()).sell_tax_rate, 0.0005)
        self.assertEqual(book.for_date(dt(3).date()).sell_tax_rate, 0.001)

    def test_missing_tax_or_transfer_rate_is_rejected(self):
        entry = self._entry("2026-01-01", None)
        del entry["stamp_duty_sell_rate"]
        with self.assertRaisesRegex(ValueError, "stamp_duty_sell_rate"):
            self._load([entry])

        entry = self._entry("2026-01-01", None)
        del entry["transfer_fee_rate"]
        with self.assertRaisesRegex(ValueError, "transfer_fee_rate"):
            self._load([entry])

    def test_uncovered_date_and_overlapping_periods_fail_closed(self):
        book = self._load([self._entry("2026-01-02", None)])
        with self.assertRaisesRegex(ValueError, "没有生效费率"):
            book.for_date(dt(1).date())

        with self.assertRaisesRegex(ValueError, "overlap"):
            self._load([
                self._entry("2026-01-01", "2026-01-03"),
                self._entry("2026-01-03", None),
            ])

    def test_backtest_uses_fee_schedule_effective_on_each_fill_date(self):
        book = self._load([
            self._entry("2026-01-01", "2026-01-02"),
            self._entry("2026-01-03", None, tax="0.001"),
        ])
        engine = EventBacktester(2000, book)
        bars = [bar(1), bar(2), bar(3)]
        orders = [
            order("buy", Side.BUY, 1, qty=100),
            order("sell", Side.SELL, 2, qty=100),
        ]
        report = engine.run(bars, orders)
        self.assertAlmostEqual(report.total_fees, 1.0)

    def test_backtest_rejects_uncovered_execution_dates_before_running(self):
        book = self._load([self._entry("2026-01-02", None)])
        engine = EventBacktester(2000, book)
        with self.assertRaisesRegex(ValueError, "没有生效费率"):
            engine.run([bar(1), bar(2)], [order("buy", Side.BUY, 1, qty=100)])


    def test_fee_schedule_book_validates_complete_session_coverage(self):
        book = self._load([
            self._entry("2026-01-01", "2026-01-02"),
            self._entry("2026-01-03", None),
        ])
        book.validate_dates([dt(1).date(), dt(2).date(), dt(3).date()])
        with self.assertRaisesRegex(ValueError, "没有生效费率"):
            book.validate_dates([dt(1).date(), date(2025, 12, 31)])

    def test_fee_schedule_cannot_omit_tax_or_transfer_rates(self):
        from qiyun.backtest import FeeSchedule

        with self.assertRaises(TypeError):
            FeeSchedule(0.0003, 5)

    def test_boolean_fee_values_are_not_accepted_from_config(self):
        entry = self._entry("2026-01-01", None)
        entry["stamp_duty_sell_rate"] = True
        with self.assertRaisesRegex(ValueError, "费用配置数值无效"):
            self._load([entry])




class DividendIdentityAndMetricReconciliationTests(unittest.TestCase):
    def test_same_action_id_across_securities_and_input_order_are_safe(self):
        engine = EventBacktester(10000, FeeSchedule(0, 0, 0, 0))
        codes = ("600000", "000001")
        bars = []
        for code in codes:
            for day in range(1, 5):
                price = 10.0 if day <= 2 else 9.5
                bars.append(HistoricalBar(code, dt(day), price, price, "verified-fixture"))
        orders, actions = [], []
        for code in codes:
            orders.extend((
                BacktestOrder("buy-" + code, code, Side.BUY, 100, dt(1), "entry"),
                BacktestOrder("sell-" + code, code, Side.SELL, 100, dt(2), "exit"),
            ))
            actions.append(BacktestCorporateAction(
                action_id="provider-action-7", code=code,
                effective_date=dt(3).date(), split_numerator=1,
                split_denominator=1, cash_dividend_per_share=0.5,
                withholding_rate=0.0, payable_date=dt(4).date(),
                source="signed-corporate-action-fixture",
            ))
        forward = engine.run(bars, orders, actions)
        reverse = engine.run(bars, orders, list(reversed(actions)))
        self.assertEqual(forward.closed_trade_count, 2)
        self.assertAlmostEqual(forward.realized_pnl, 0.0)
        self.assertAlmostEqual(forward.price_only_realized_pnl, -100.0)
        self.assertAlmostEqual(forward.final_asset, 10000.0)
        self.assertAlmostEqual(forward.equity_curve[-2][1], 10000.0)
        self.assertEqual(forward.realized_pnl, reverse.realized_pnl)
        self.assertEqual(forward.price_only_realized_pnl, reverse.price_only_realized_pnl)
        self.assertEqual(forward.final_asset, reverse.final_asset)
        self.assertEqual(forward.equity_curve, reverse.equity_curve)

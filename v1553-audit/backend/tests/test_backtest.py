import unittest
import sys
from pathlib import Path
from datetime import datetime, timezone
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qiyun.backtest import (BacktestOrder, EventBacktester, FeeSchedule,
                            HistoricalBar, chronological_split, walk_forward_splits)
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
        self.assertEqual(report.closed_trade_count, 2)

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

if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import datetime, timedelta, timezone

from qiyun.backtest import EventBacktester, FeeSchedule, HistoricalBar
from qiyun.ledger import Side
from qiyun.signals import sma_crossover_orders, time_series_momentum_orders


UTC = timezone.utc


def make_bars(closes):
    result = []
    for i, close in enumerate(closes, 1):
        stamp = datetime(2025, 1, 1, 15, tzinfo=UTC) + timedelta(days=i)
        result.append(HistoricalBar("600000", stamp, close, close, "test"))
    return result


class SmaCrossoverSignalTests(unittest.TestCase):
    def test_signals_use_completed_bar_and_emit_next_session_orders(self):
        # Fast average crosses above the slow average, then back below.
        closes = [10, 10, 10, 10, 10, 12, 13, 9, 8]
        bars = make_bars(closes)
        orders = sma_crossover_orders(bars, fast_window=2, slow_window=3)
        self.assertEqual([o.side for o in orders], [Side.BUY, Side.SELL])
        self.assertEqual(orders[0].signal_at, bars[5].timestamp)
        self.assertEqual(orders[1].signal_at, bars[7].timestamp)
        report = EventBacktester(100000, FeeSchedule(0, 0)).run(bars, orders)
        self.assertEqual(report.trades[0].executed_at, bars[6].timestamp)
        self.assertEqual(report.trades[1].executed_at, bars[8].timestamp)

    def test_rejects_invalid_windows_quantity_and_duplicate_bars(self):
        bars = make_bars([10, 11, 12, 13])
        with self.assertRaises(ValueError):
            sma_crossover_orders(bars, fast_window=3, slow_window=3)
        with self.assertRaises(ValueError):
            sma_crossover_orders(bars, quantity=True)
        with self.assertRaises(ValueError):
            sma_crossover_orders(bars, quantity=150)
        with self.assertRaises(ValueError):
            sma_crossover_orders(bars + [bars[0]], fast_window=1, slow_window=2)

    def test_time_series_momentum_emits_regime_changes_and_next_session_fills(self):
        bars = make_bars([10, 9, 8, 7, 8, 9, 10, 8, 6])
        orders = time_series_momentum_orders(bars, lookback=2)
        self.assertEqual([o.side for o in orders], [Side.BUY, Side.SELL])
        self.assertEqual(orders[0].signal_at, bars[5].timestamp)
        self.assertEqual(orders[1].signal_at, bars[7].timestamp)
        report = EventBacktester(100000, FeeSchedule(0, 0)).run(bars, orders)
        self.assertEqual(report.trades[0].executed_at, bars[6].timestamp)
        self.assertEqual(report.trades[1].executed_at, bars[8].timestamp)

    def test_time_series_momentum_rejects_bad_inputs(self):
        bars = make_bars([10, 9, 8, 9])
        with self.assertRaises(ValueError): time_series_momentum_orders(bars, lookback=0)
        with self.assertRaises(ValueError): time_series_momentum_orders(bars, quantity=150)
        with self.assertRaises(ValueError): time_series_momentum_orders(bars + [bars[0]], lookback=1)
    def test_no_signal_before_slow_window_has_enough_history(self):
        bars = make_bars([10, 11, 12, 13])
        self.assertEqual(sma_crossover_orders(bars, fast_window=1, slow_window=3), ())


if __name__ == "__main__":
    unittest.main()

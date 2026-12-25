import unittest
from datetime import date, datetime, timedelta, timezone

from qiyun.backtest import BacktestCorporateAction, FeeSchedule, HistoricalBar
from qiyun.strategy_comparison import _adjusted_signal_bars
from qiyun.strategy_comparison import run_baseline_strategy_comparison


def make_bars(closes):
    start = date(2025, 1, 1)
    return tuple(
        HistoricalBar(
            "600000",
            datetime.combine(start + timedelta(days=i), datetime.min.time()).replace(
                hour=15, tzinfo=timezone.utc
            ),
            close, close, "unit-test",
        )
        for i, close in enumerate(closes)
    )


class BaselineStrategyComparisonTests(unittest.TestCase):
    def test_compares_four_strategies_and_ranks_on_validation(self):
        closes = [10 + ((i % 16) if i % 32 < 16 else (32 - i % 32)) * 0.1
                  for i in range(48)]
        bars = make_bars(closes)
        results = run_baseline_strategy_comparison(
            bars,
            train_end=bars[15].timestamp.date(),
            validation_end=bars[30].timestamp.date(),
            test_end=bars[45].timestamp.date(),
            initial_cash=100000,
            fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
            sma_fast=2, sma_slow=5, momentum_lookback=3,
            mean_reversion_lookback=5,
            breakout_entry_lookback=5, breakout_exit_lookback=3,
        )
        self.assertEqual(
            {item.strategy for item in results},
            {"sma_crossover", "time_series_momentum", "mean_reversion", "close_breakout"},
        )
        self.assertEqual(sorted(item.validation_rank for item in results), [1, 2, 3, 4])
        self.assertTrue(all(item.test.start == bars[30].timestamp.date() for item in results))
        self.assertTrue(all(item.test.end_exclusive == bars[45].timestamp.date()
                            for item in results))

    def test_next_session_fill_on_partition_boundary_is_excluded(self):
        bars = make_bars([10, 10, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23])
        train_end = bars[3].timestamp.date()
        results = run_baseline_strategy_comparison(
            bars,
            train_end=train_end,
            validation_end=bars[7].timestamp.date(),
            test_end=bars[12].timestamp.date(),
            initial_cash=100000,
            fees=FeeSchedule(0, 0),
            sma_fast=1, sma_slow=2, momentum_lookback=2,
            mean_reversion_lookback=3,
            breakout_entry_lookback=2, breakout_exit_lookback=2,
        )
        sma = next(item for item in results if item.strategy == "sma_crossover")
        # The crossover is signalled on the session before train_end. Its
        # next-session fill would land on train_end, outside [first, train_end).
        self.assertEqual(sma.train.trade_count, 0)

    def test_signal_history_is_adjusted_without_changing_pre_ex_date_signal_scale(self):
        bars = make_bars([10 + i * 0.1 for i in range(48)])
        action = BacktestCorporateAction(
            "split-dividend", "600000", bars[25].timestamp.date(),
            2, 1, 0.10, 0.10, bars[30].timestamp.date(), "verified-source",
        )
        adjusted = _adjusted_signal_bars(bars, (action,))
        previous_close = bars[24].close
        factor = 0.5 * (previous_close - 0.10) / previous_close
        self.assertAlmostEqual(adjusted[0].close, bars[0].close * factor)
        self.assertAlmostEqual(adjusted[24].close, bars[24].close * factor)
        self.assertEqual(adjusted[25].close, bars[25].close)
        self.assertEqual(adjusted[47].close, bars[47].close)

    def test_comparison_passes_corporate_actions_to_each_period_backtest(self):
        closes = [10 + ((i % 16) if i % 32 < 16 else (32 - i % 32)) * 0.1
                  for i in range(48)]
        bars = make_bars(closes)
        action = BacktestCorporateAction(
            "cmp-action", "600000", bars[25].timestamp.date(),
            2, 1, 0.10, 0.10, bars[26].timestamp.date(), "verified-source",
        )
        results = run_baseline_strategy_comparison(
            bars,
            train_end=bars[15].timestamp.date(),
            validation_end=bars[30].timestamp.date(),
            test_end=bars[45].timestamp.date(),
            initial_cash=100000,
            fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
            corporate_actions=(action,),
            sma_fast=2, sma_slow=5, momentum_lookback=3,
            mean_reversion_lookback=5,
            breakout_entry_lookback=5, breakout_exit_lookback=3,
        )
        self.assertEqual(len(results), 4)

    def test_rejects_multi_security_and_invalid_partitions(self):
        bars = make_bars([10 + i * 0.1 for i in range(20)])
        common = dict(
            train_end=bars[5].timestamp.date(),
            validation_end=bars[10].timestamp.date(),
            test_end=bars[15].timestamp.date(),
            initial_cash=100000,
            fees=FeeSchedule(0, 0),
        )
        with self.assertRaisesRegex(ValueError, "单一证券"):
            run_baseline_strategy_comparison(
                bars + (HistoricalBar("000001", bars[-1].timestamp, 10, 10, "test"),),
                **common,
            )
        with self.assertRaises(ValueError):
            run_baseline_strategy_comparison(
                bars, **{**common, "validation_end": common["train_end"]}
            )


if __name__ == "__main__":
    unittest.main()

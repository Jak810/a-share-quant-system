import unittest
from datetime import date, datetime, timedelta, timezone

from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.research_runner import run_sma_parameter_grid, run_sma_parameter_grid_from_store
from qiyun.data_ingest import DataBatch, OHLCVBar
from qiyun.market_store import SQLiteMarketStore
import tempfile
from pathlib import Path


def bars_for_days(n=36):
    result = []
    for i in range(n):
        # Repeating trends create several crossovers without using future data.
        close = 10 + (i % 12 if i % 24 < 12 else 12 - i % 12) * 0.2
        day = date(2025, 1, 1) + timedelta(days=i)
        result.append(HistoricalBar("600000", datetime(day.year, day.month, day.day,
                                                       15, tzinfo=timezone.utc),
                                    close, close, "unit-test"))
    return result


class SmaGridResearchTests(unittest.TestCase):
    def test_grid_is_bounded_and_ranked_by_validation_only(self):
        history = bars_for_days()
        result = run_sma_parameter_grid(
            history, fast_windows=(2, 3), slow_windows=(5, 7),
            train_end=history[15].timestamp.date(),
            validation_end=history[25].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
        )
        self.assertEqual(len(result), 4)
        self.assertEqual(sorted(x.validation_rank for x in result), [1, 2, 3, 4])
        self.assertTrue(all(x.test.start > x.validation.start for x in result))
        self.assertTrue(all(x.test.trade_count >= 0 for x in result))

    def test_store_bridge_uses_explicit_source_and_adjustment_and_rejects_missing_code(self):
        history = bars_for_days()
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMarketStore(Path(tmp) / "market.db")
            normalized = tuple(OHLCVBar(
                code=bar.code, timestamp=bar.timestamp,
                open=bar.open, high=max(bar.open, bar.close),
                low=min(bar.open, bar.close), close=bar.close,
                volume=100000, amount=1000000, source="verified-test-feed",
                adjustment_basis="raw", suspended=False,
                limit_up=False, limit_down=False,
            ) for bar in history)
            store.write_batch(DataBatch(normalized, "verified-test-feed", "a" * 64,
                                         len(normalized), "raw"))
            kwargs = dict(
                codes=("600000",), start_date=history[0].timestamp.date(),
                end_date=history[-1].timestamp.date(), source="verified-test-feed",
                adjustment_basis="raw", fast_windows=(2,), slow_windows=(5,),
                train_end=history[15].timestamp.date(),
                validation_end=history[25].timestamp.date(),
                test_end=history[-1].timestamp.date(), initial_cash=100000,
                fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
            )
            result = run_sma_parameter_grid_from_store(store, **kwargs)
            self.assertEqual(len(result), 1)
            with self.assertRaisesRegex(ValueError, "未覆盖请求证券"):
                run_sma_parameter_grid_from_store(
                    store, **{**kwargs, "codes": ("600000", "000001")}
                )

    def test_rejects_unbounded_grid_bad_windows_and_bad_dates(self):
        history = bars_for_days()
        common = dict(bars=history, train_end=history[15].timestamp.date(),
                      validation_end=history[25].timestamp.date(),
                      test_end=history[-1].timestamp.date(), initial_cash=100000,
                      fees=FeeSchedule(0, 0))
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(2, 3), slow_windows=(4, 5),
                                   max_combinations=3)
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(True,), slow_windows=(5,))
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(3,), slow_windows=(2,))
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(2, 2), slow_windows=(5,))


if __name__ == "__main__":
    unittest.main()

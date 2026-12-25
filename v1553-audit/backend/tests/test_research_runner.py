import unittest
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

from qiyun.backtest import BacktestCorporateAction, FeeSchedule, HistoricalBar
from qiyun.research_runner import run_sma_parameter_grid, run_sma_parameter_grid_from_store
from qiyun.data_ingest import DataBatch, OHLCVBar
from qiyun.market_store import SQLiteMarketStore
from qiyun.data_quality import DatasetQualityEvidence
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
            canonical_rows = [{
                "code": bar.code, "timestamp": bar.timestamp.isoformat(),
                "open": float(bar.open), "high": float(bar.high), "low": float(bar.low),
                "close": float(bar.close), "volume": float(bar.volume), "amount": float(bar.amount),
                "source": bar.source, "adjustment_basis": bar.adjustment_basis,
                "suspended": bar.suspended, "limit_up": bar.limit_up,
                "limit_down": bar.limit_down,
            } for bar in normalized]
            digest = hashlib.sha256(json.dumps(
                canonical_rows, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            ).encode("utf-8")).hexdigest()
            quality = DatasetQualityEvidence(
                dataset_sha256=digest, observation_count=len(normalized),
                duplicate_observation_count=0, missing_observation_count=0,
                invalid_price_volume_count=0, timestamp_regression_count=0,
                future_available_at_count=0, security_coverage_ratio=1.0,
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                trading_calendar_verified=True,
            )
            kwargs = dict(
                codes=("600000",), start_date=history[0].timestamp.date(),
                end_date=history[-1].timestamp.date(), source="verified-test-feed",
                adjustment_basis="raw", fast_windows=(2,), slow_windows=(5,),
                train_end=history[15].timestamp.date(),
                validation_end=history[25].timestamp.date(),
                test_end=history[-1].timestamp.date(), initial_cash=100000,
                fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
                quality_evidence=quality,
            )
            result = run_sma_parameter_grid_from_store(store, **kwargs)
            self.assertEqual(len(result), 1)
            with self.assertRaisesRegex(ValueError, "未覆盖请求证券"):
                run_sma_parameter_grid_from_store(
                    store, **{**kwargs, "codes": ("600000", "000001")}
                )
            with self.assertRaisesRegex(ValueError, "摘要与实际行情快照不匹配"):
                run_sma_parameter_grid_from_store(
                    store, **{**kwargs, "quality_evidence": DatasetQualityEvidence(
                        dataset_sha256="b" * 64, observation_count=len(normalized),
                        duplicate_observation_count=0, missing_observation_count=0,
                        invalid_price_volume_count=0, timestamp_regression_count=0,
                        future_available_at_count=0, security_coverage_ratio=1.0,
                        source_lineage_verified=True, corporate_actions_point_in_time=True,
                        trading_calendar_verified=True,
                    )}
                )
            blocked = DatasetQualityEvidence(
                dataset_sha256=digest, observation_count=len(normalized),
                duplicate_observation_count=1, missing_observation_count=0,
                invalid_price_volume_count=0, timestamp_regression_count=0,
                future_available_at_count=0, security_coverage_ratio=1.0,
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                trading_calendar_verified=True,
            )
            with self.assertRaisesRegex(ValueError, "数据质量门禁未通过"):
                run_sma_parameter_grid_from_store(
                    store, **{**kwargs, "quality_evidence": blocked}
                )

    def test_sma_grid_adjusts_signal_history_and_applies_split_actions(self):
        closes = [10, 10, 12, 13, 14, 7.2, 7.1, 6.8, 6.5, 6.2, 6.1, 6.0]
        history = [
            HistoricalBar(
                "600000",
                datetime(2025, 1, 1, 15, tzinfo=timezone.utc) + timedelta(days=i),
                close, close, "unit-test",
            )
            for i, close in enumerate(closes)
        ]
        action = BacktestCorporateAction(
            action_id="split-2-for-1", code="600000",
            effective_date=history[5].timestamp.date(),
            split_numerator=2, split_denominator=1,
            cash_dividend_per_share=0, withholding_rate=0,
            payable_date=history[5].timestamp.date(), source="verified-test-action",
        )
        result = run_sma_parameter_grid(
            history, fast_windows=(1,), slow_windows=(2,),
            train_end=history[8].timestamp.date(),
            validation_end=history[10].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0, 0),
            corporate_actions=(action,),
        )
        self.assertEqual(len(result), 1)
        self.assertGreaterEqual(result[0].train.trade_count, 1)

    def test_sma_grid_rejects_corporate_action_without_ex_date_bar(self):
        history = bars_for_days()
        action = BacktestCorporateAction(
            action_id="missing-ex-date", code="600000",
            effective_date=date(2024, 12, 31),
            split_numerator=2, split_denominator=1,
            cash_dividend_per_share=0, withholding_rate=0,
            payable_date=date(2024, 12, 31), source="verified-test-action",
        )
        with self.assertRaisesRegex(ValueError, "除权日必须有唯一行情"):
            run_sma_parameter_grid(
                history, fast_windows=(2,), slow_windows=(5,),
                train_end=history[15].timestamp.date(),
                validation_end=history[25].timestamp.date(),
                test_end=history[-1].timestamp.date(),
                initial_cash=100000, fees=FeeSchedule(0, 0),
                corporate_actions=(action,),
            )

    def test_sma_grid_applies_corporate_actions_per_security(self):
        first = bars_for_days()
        second = [
            HistoricalBar("000001", item.timestamp, item.open * 2, item.close * 2, "unit-test")
            for item in first
        ]
        combined = sorted(first + second, key=lambda item: (item.timestamp, item.code))
        action = BacktestCorporateAction(
            action_id="600000-split", code="600000",
            effective_date=first[20].timestamp.date(),
            split_numerator=2, split_denominator=1,
            cash_dividend_per_share=0, withholding_rate=0,
            payable_date=first[20].timestamp.date(), source="verified-test-action",
        )
        result = run_sma_parameter_grid(
            combined, fast_windows=(2,), slow_windows=(5,),
            train_end=first[15].timestamp.date(),
            validation_end=first[25].timestamp.date(),
            test_end=first[-1].timestamp.date(),
            initial_cash=200000, fees=FeeSchedule(0, 0),
            corporate_actions=(action,),
        )
        self.assertEqual(len(result), 1)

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


    def test_next_session_fill_on_partition_boundary_is_excluded(self):
        history = [
            HistoricalBar(
                "600000",
                datetime(2025, 1, 1, 15, tzinfo=timezone.utc) + timedelta(days=i),
                close, close, "unit-test",
            )
            for i, close in enumerate([10, 10, 12, 13, 14, 15, 16, 17, 18, 19])
        ]
        result = run_sma_parameter_grid(
            history, fast_windows=(1,), slow_windows=(2,),
            train_end=history[3].timestamp.date(),
            validation_end=history[6].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0, 0),
        )
        # Signal occurs on history[2]; its next-session fill is exactly
        # train_end and must not leak into the preceding training partition.
        self.assertEqual(result[0].train.trade_count, 0)


if __name__ == "__main__":
    unittest.main()

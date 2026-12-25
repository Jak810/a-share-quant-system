import unittest
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

from qiyun.backtest import BacktestCorporateAction, FeeSchedule, FeeScheduleBook, HistoricalBar
from qiyun.research_runner import (run_sma_parameter_grid, run_sma_parameter_grid_from_store,
                                    run_registered_sma_parameter_grid)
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


class RecordingStub:
    def __init__(self):
        self.calls = []

    def run_experiment(self, candidate_id, *, execute, **kwargs):
        result = execute()
        self.calls.append({"candidate_id": candidate_id, **kwargs, "result": result})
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

    def test_registered_grid_records_each_parameter_trial_before_return(self):
        history = bars_for_days()
        recorder = RecordingStub()
        result = run_registered_sma_parameter_grid(
            history, fast_windows=(2, 3), slow_windows=(5,),
            train_end=history[15].timestamp.date(),
            validation_end=history[25].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
            recorder=recorder, candidate_id="sma-candidate",
            family_id="family-2026-01", run_id="run-001",
            dataset_sha256="a" * 64, dataset_cutoff=history[-1].timestamp,
            artifact_sha256="b" * 64, created_by="research-test",
            max_combinations=2,
            clock=lambda: datetime(2026, 12, 25, tzinfo=timezone.utc),
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(len(recorder.calls), 2)
        self.assertEqual(
            [call["experiment_id"] for call in recorder.calls],
            ["run-001:sma:2:5", "run-001:sma:3:5"],
        )
        self.assertTrue(all(call["result"]["strategy"] == "sma_crossover"
                            for call in recorder.calls))
        self.assertTrue(all(len(call["config_sha256"]) == 64
                            for call in recorder.calls))

    def test_registered_grid_rejects_malformed_hash_and_future_bars(self):
        history = bars_for_days()
        recorder = RecordingStub()
        common = dict(
            bars=history, fast_windows=(2,), slow_windows=(5,),
            train_end=history[15].timestamp.date(),
            validation_end=history[25].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0),
            recorder=recorder, candidate_id="sma-candidate",
            family_id="family-2026-01", run_id="run-002",
            dataset_sha256="a" * 64, dataset_cutoff=history[-1].timestamp,
            artifact_sha256="b" * 64, created_by="research-test",
        )
        with self.assertRaisesRegex(ValueError, "dataset_sha256"):
            run_registered_sma_parameter_grid(**{**common, "dataset_sha256": "z" * 64})
        with self.assertRaisesRegex(ValueError, "晚于数据可用截止时间"):
            run_registered_sma_parameter_grid(**{
                **common, "dataset_cutoff": history[-2].timestamp,
            })
        self.assertEqual(recorder.calls, [])

    def test_rejects_unbounded_grid_bad_windows_and_bad_dates(self):
        history = bars_for_days()
        common = dict(bars=history, train_end=history[15].timestamp.date(),
                      validation_end=history[25].timestamp.date(),
                      test_end=history[-1].timestamp.date(), initial_cash=100000,
                      fees=FeeSchedule(0, 0, 0, 0))
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(2, 3), slow_windows=(4, 5),
                                   max_combinations=3)
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(True,), slow_windows=(5,))
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(3,), slow_windows=(2,))
        with self.assertRaises(ValueError):
            run_sma_parameter_grid(**common, fast_windows=(2, 2), slow_windows=(5,))


    def test_boundary_long_state_is_seeded_into_validation_and_test(self):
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
            initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0),
        )
        # The original crossover occurs before the validation boundary. It
        # must not fill in train, but the long state must seed validation.
        self.assertEqual(result[0].train.trade_count, 0)
        self.assertEqual(result[0].validation.trade_count, 1)
        self.assertEqual(result[0].test.trade_count, 1)

    def test_sma_segment_seed_uses_only_data_available_at_its_boundary(self):
        closes = [10, 10, 12, 13, 14, 13, 12, 11, 10, 9]
        history = [
            HistoricalBar(
                "600000",
                datetime(2025, 1, 1, 15, tzinfo=timezone.utc) + timedelta(days=i),
                close, close, "unit-test",
            )
            for i, close in enumerate(closes)
        ]
        result = run_sma_parameter_grid(
            history, fast_windows=(1,), slow_windows=(2,),
            train_end=history[3].timestamp.date(),
            validation_end=history[6].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0),
        )
        # The boundary is long even though later unseen prices reverse the
        # trend. Validation must seed from day 4, while test starts flat at day 7.
        self.assertEqual(result[0].validation.trade_count, 1)
        self.assertEqual(result[0].test.trade_count, 0)

    def test_flat_sma_state_does_not_seed_a_segment_position(self):
        history = [
            HistoricalBar(
                "600000",
                datetime(2025, 1, 1, 15, tzinfo=timezone.utc) + timedelta(days=i),
                10, 10, "unit-test",
            )
            for i in range(12)
        ]
        result = run_sma_parameter_grid(
            history, fast_windows=(1,), slow_windows=(2,),
            train_end=history[3].timestamp.date(),
            validation_end=history[7].timestamp.date(),
            test_end=history[-1].timestamp.date(),
            initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0),
        )
        self.assertEqual(result[0].validation.trade_count, 0)
        self.assertEqual(result[0].test.trade_count, 0)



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
            initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0),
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
                initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0),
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
            initial_cash=200000, fees=FeeSchedule(0, 0, 0, 0),
            corporate_actions=(action,),
        )
        self.assertEqual(len(result), 1)


    def test_sma_grid_accepts_effective_dated_fee_book(self):
        history = bars_for_days()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fees.json"
            path.write_text(json.dumps({"schedules": [
                {
                    "effective_from": "2024-12-31",
                    "effective_to": "2025-01-18",
                    "commission_rate": "0.0003",
                    "minimum_commission_cny": "5",
                    "stamp_duty_sell_rate": "0.0005",
                    "transfer_fee_rate": "0.00001",
                    "slippage_bps": "5",
                },
                {
                    "effective_from": "2025-01-19",
                    "effective_to": None,
                    "commission_rate": "0.0003",
                    "minimum_commission_cny": "5",
                    "stamp_duty_sell_rate": "0.001",
                    "transfer_fee_rate": "0.00001",
                    "slippage_bps": "5",
                },
            ]}), encoding="utf-8")
            book = FeeScheduleBook.from_json(path)
            result = run_sma_parameter_grid(
                history, fast_windows=(2,), slow_windows=(5,),
                train_end=history[15].timestamp.date(),
                validation_end=history[25].timestamp.date(),
                test_end=history[-1].timestamp.date(),
                initial_cash=100000, fees=book,
            )
            self.assertEqual(len(result), 1)
            self.assertGreaterEqual(result[0].validation.total_fees, 0)

    def test_sma_grid_rejects_fee_book_with_uncovered_warmup_dates(self):
        history = bars_for_days()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fees.json"
            path.write_text(json.dumps({"schedules": [{
                "effective_from": "2025-01-10",
                "effective_to": None,
                "commission_rate": "0.0003",
                "minimum_commission_cny": "5",
                "stamp_duty_sell_rate": "0.0005",
                "transfer_fee_rate": "0.00001",
                "slippage_bps": "5",
            }]}), encoding="utf-8")
            book = FeeScheduleBook.from_json(path)
            with self.assertRaisesRegex(ValueError, "没有生效费率"):
                run_sma_parameter_grid(
                    history, fast_windows=(2,), slow_windows=(5,),
                    train_end=history[15].timestamp.date(),
                    validation_end=history[25].timestamp.date(),
                    test_end=history[-1].timestamp.date(),
                    initial_cash=100000, fees=book,
                )

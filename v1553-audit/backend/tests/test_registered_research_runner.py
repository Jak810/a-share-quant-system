import hashlib
import json
import tempfile
from pathlib import Path
import unittest
from datetime import date, datetime, timedelta, timezone

from qiyun.backtest import BacktestCorporateAction, FeeSchedule, FeeScheduleBook, HistoricalBar
from qiyun.algorithm_research import AlgorithmResearchRegistry
from qiyun.experiment_registry import AppendOnlyExperimentRegistry
from qiyun.research_experiment_pipeline import ResearchExperimentRecorder
from qiyun.research_runner import run_registered_sma_parameter_grid


class CapturingRecorder:
    def __init__(self):
        self.calls = []

    def run_experiment(self, candidate_id, *, execute, clock, **metadata):
        started = clock()
        result = execute()
        finished = clock()
        self.calls.append({
            "candidate_id": candidate_id,
            "metadata": metadata,
            "started": started,
            "finished": finished,
            "result": result,
        })
        return result


def make_bars():
    rows = []
    for i in range(40):
        close = 10 + (i % 12 if i % 24 < 12 else 12 - i % 12) * 0.2
        day = date(2025, 1, 1) + timedelta(days=i)
        rows.append(HistoricalBar(
            "600000", datetime(day.year, day.month, day.day, 15, tzinfo=timezone.utc),
            close, close, "unit-test",
        ))
    return rows


class RegisteredSmaRunnerTests(unittest.TestCase):
    def test_each_parameter_trial_is_recorded_before_execution_and_ranked(self):
        recorder = CapturingRecorder()
        moments = iter((
            datetime(2026, 12, 24, 9, tzinfo=timezone.utc) + timedelta(seconds=i)
            for i in range(8)
        ))
        dataset = "b" * 64
        artifact = "a" * 64
        results = run_registered_sma_parameter_grid(
            make_bars(), fast_windows=(2, 3), slow_windows=(5, 7),
            train_end=date(2025, 1, 16), validation_end=date(2025, 1, 26),
            test_end=date(2025, 2, 9), initial_cash=100000,
            fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
            recorder=recorder, candidate_id="sma-baseline",
            family_id="baseline", run_id="batch-20261224",
            dataset_sha256=dataset,
            dataset_cutoff=datetime(2025, 2, 10, tzinfo=timezone.utc),
            artifact_sha256=artifact, created_by="research-runner",
            clock=lambda: next(moments),
        )
        self.assertEqual(len(recorder.calls), 4)
        self.assertEqual(len(results), 4)
        self.assertEqual(sorted(item.validation_rank for item in results), [1, 2, 3, 4])
        ids = [item["metadata"]["experiment_id"] for item in recorder.calls]
        self.assertEqual(len(set(ids)), 4)
        for call in recorder.calls:
            self.assertEqual(call["metadata"]["dataset_sha256"], dataset)
            self.assertEqual(call["metadata"]["artifact_sha256"], artifact)
            self.assertEqual(call["result"]["strategy"], "sma_crossover")
            self.assertIn("train", call["result"])
            self.assertIn("validation", call["result"])
            self.assertIn("test", call["result"])
            validation = call["result"]["validation"]
            self.assertGreaterEqual(len(validation["observation_dates"]), 8)
            self.assertEqual(len(validation["observation_dates"]), len(validation["daily_returns"]))
            self.assertEqual(len(validation["observation_dates"]), len(validation["daily_equity"]))
            self.assertEqual(validation["observation_dates"], sorted(validation["observation_dates"]))
            self.assertEqual(len(call["metadata"]["config_sha256"]), 64)


    def test_integrates_with_real_durable_recorder_and_seals_family(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            algorithm = AlgorithmResearchRegistry(root / "algorithm.sqlite3")
            inventory = AppendOnlyExperimentRegistry(root / "inventory.sqlite3")
            algorithm.register(
                candidate_id="sma-candidate", name="SMA baseline", family="baseline",
                source_uri="https://example.org/sma", source_license="MIT",
                discovered_by="test",
                discovered_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            )
            artifact = "a" * 64
            algorithm.record_implementation(
                "sma-candidate", code_sha256=artifact, implementer_id="test",
                implemented_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
            )
            recorder = ResearchExperimentRecorder(algorithm, inventory)
            moments = iter(
                datetime(2026, 12, 24, 9, tzinfo=timezone.utc) + timedelta(seconds=i)
                for i in range(8)
            )
            results = run_registered_sma_parameter_grid(
                make_bars(), fast_windows=(2, 3), slow_windows=(5, 7),
                train_end=date(2025, 1, 16), validation_end=date(2025, 1, 26),
                test_end=date(2025, 2, 9), initial_cash=100000,
                fees=FeeSchedule(0.0003, 5, 0.0005, 0, 5),
                recorder=recorder, candidate_id="sma-candidate",
                family_id="baseline", run_id="durable-batch",
                dataset_sha256="b" * 64,
                dataset_cutoff=datetime(2025, 2, 10, tzinfo=timezone.utc),
                artifact_sha256=artifact, created_by="test",
                clock=lambda: next(moments),
            )
            self.assertEqual(len(results), 4)
            self.assertEqual(recorder.verify_family_inventory_parity("baseline"), 4)
            sealed = inventory.seal(
                "baseline", now=datetime(2026, 12, 24, 10, tzinfo=timezone.utc),
            )
            self.assertEqual(sealed.experiment_count, 4)

    def test_rejects_duplicate_or_oversized_parameter_grid_before_recording(self):
        recorder = CapturingRecorder()
        common = dict(
            bars=make_bars(), train_end=date(2025, 1, 16),
            validation_end=date(2025, 1, 26), test_end=date(2025, 2, 9),
            initial_cash=100000, fees=FeeSchedule(0, 0, 0, 0), recorder=recorder,
            candidate_id="sma", family_id="baseline", run_id="run",
            dataset_sha256="b" * 64,
            dataset_cutoff=datetime(2025, 2, 10, tzinfo=timezone.utc),
            artifact_sha256="a" * 64, created_by="test",
        )
        with self.assertRaises(ValueError):
            run_registered_sma_parameter_grid(
                **common, fast_windows=(2, 2), slow_windows=(5,),
            )
        with self.assertRaises(ValueError):
            run_registered_sma_parameter_grid(
                **common, fast_windows=(2, 3), slow_windows=(5, 7),
                max_combinations=3,
            )
        self.assertEqual(recorder.calls, [])



    def test_registered_sma_runner_hashes_corporate_action_assumptions(self):
        recorder = CapturingRecorder()
        history = make_bars()
        action = BacktestCorporateAction(
            action_id="split-action-registered", code="600000",
            effective_date=history[20].timestamp.date(),
            split_numerator=2, split_denominator=1,
            cash_dividend_per_share=0, withholding_rate=0,
            payable_date=history[20].timestamp.date(), source="verified-test-action",
        )
        result = run_registered_sma_parameter_grid(
            history, fast_windows=(2,), slow_windows=(5,),
            train_end=date(2025, 1, 16), validation_end=date(2025, 1, 26),
            test_end=date(2025, 2, 9), initial_cash=100000,
            fees=FeeSchedule(0, 0, 0, 0), recorder=recorder,
            candidate_id="sma-baseline", family_id="baseline-actions",
            run_id="action-run", dataset_sha256="b" * 64,
            dataset_cutoff=datetime(2025, 2, 10, tzinfo=timezone.utc),
            artifact_sha256="a" * 64, created_by="research-runner",
            corporate_actions=(action,),
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(len(recorder.calls[0]["metadata"]["config_sha256"]), 64)


    def test_registered_sma_runner_records_effective_dated_fee_book(self):
        recorder = CapturingRecorder()
        history = make_bars()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fees.json"
            path.write_text(json.dumps({"schedules": [{
                "effective_from": "2024-12-31",
                "effective_to": None,
                "commission_rate": "0.0003",
                "minimum_commission_cny": "5",
                "stamp_duty_sell_rate": "0.0005",
                "transfer_fee_rate": "0.00001",
                "slippage_bps": "5",
            }]}), encoding="utf-8")
            book = FeeScheduleBook.from_json(path)
            result = run_registered_sma_parameter_grid(
                history, fast_windows=(2,), slow_windows=(5,),
                train_end=date(2025, 1, 16), validation_end=date(2025, 1, 26),
                test_end=date(2025, 2, 9), initial_cash=100000, fees=book,
                recorder=recorder, candidate_id="sma-baseline",
                family_id="baseline-fees", run_id="dated-fee-run",
                dataset_sha256="b" * 64,
                dataset_cutoff=datetime(2025, 2, 10, tzinfo=timezone.utc),
                artifact_sha256="a" * 64, created_by="research-runner",
            )
        self.assertEqual(len(result), 1)
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(len(recorder.calls[0]["metadata"]["config_sha256"]), 64)

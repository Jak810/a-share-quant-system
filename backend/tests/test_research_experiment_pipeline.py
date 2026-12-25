from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import json
import sqlite3
import tempfile
import unittest

from qiyun.algorithm_research import AlgorithmResearchRegistry
from qiyun.experiment_registry import AppendOnlyExperimentRegistry
from qiyun.research_experiment_pipeline import (
    ExperimentInventorySyncError,
    ResearchExperimentRecorder,
)

NOW = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)
H = "a" * 64
B = "b" * 64
C = "c" * 64


class ResearchExperimentRecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.algorithm = AlgorithmResearchRegistry(root / "algorithm.sqlite3")
        self.inventory = AppendOnlyExperimentRegistry(root / "inventory.sqlite3")
        self.algorithm.register(
            candidate_id="candidate-1", name="test strategy", family="momentum",
            source_uri="https://example.org/paper", source_license="MIT",
            discovered_by="researcher-a", discovered_at=NOW - timedelta(days=2),
        )
        self.algorithm.record_implementation(
            "candidate-1", code_sha256=H, implementer_id="engineer-a",
            implemented_at=NOW - timedelta(days=1),
        )
        self.recorder = ResearchExperimentRecorder(self.algorithm, self.inventory)

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, **changes):
        values = dict(
            family_id="momentum", experiment_id="trial-1",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, result={"sharpe": 1.2, "status": "complete"},
            outcome="SUCCEEDED", artifact_sha256=H, created_by="runner-a",
            started_at=NOW - timedelta(minutes=5), finished_at=NOW,
        )
        values.update(changes)
        return self.recorder.record_completed(
            "candidate-1", allow_unstarted_legacy=True, **values,
        )

    def test_completed_experiment_is_mirrored_and_sealable(self):
        result = self.record()
        self.assertEqual(result.latest_experiment_id, "trial-1")
        with sqlite3.connect(self.algorithm.database) as db:
            recorded = db.execute(
                "SELECT result_json FROM algorithm_experiments WHERE experiment_id=?",
                ("trial-1",),
            ).fetchone()
        self.assertIs(json.loads(recorded[0])["_legacy_import"], True)
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        sealed = self.inventory.seal("momentum", now=NOW)
        self.assertEqual(sealed.experiment_count, 1)
        self.assertEqual(self.inventory.get_sealed("momentum"), sealed)

    def test_failed_and_abandoned_trials_are_also_recorded(self):
        self.record(outcome="FAILED")
        self.record(
            experiment_id="trial-2", outcome="ABANDONED",
            dataset_cutoff=NOW - timedelta(minutes=30),
            started_at=NOW + timedelta(minutes=1),
            finished_at=NOW + timedelta(minutes=2),
        )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 2)
        self.assertEqual(self.inventory.seal("momentum", now=NOW + timedelta(minutes=3)).experiment_count, 2)

    def test_inventory_failure_is_explicit_and_retry_is_idempotent(self):
        original = self.inventory.complete_run
        def fail_once(entry):
            self.inventory.complete_run = original
            raise OSError("simulated inventory outage")
        self.inventory.complete_run = fail_once
        with self.assertRaises(ExperimentInventorySyncError) as caught:
            self.record()
        self.assertEqual(caught.exception.experiment_id, "trial-1")
        self.assertEqual(self.algorithm.get("candidate-1").latest_experiment_id, "trial-1")
        with self.assertRaisesRegex(PermissionError, "实验族库存与算法研究库"):
            self.recorder.verify_family_inventory_parity("momentum")
        # Same experiment ID and payload repairs the missing inventory mirror.
        self.record()
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        self.assertEqual(self.inventory.seal("momentum", now=NOW).experiment_count, 1)

    def test_conflicting_retry_cannot_overwrite_inventory(self):
        self.record()
        with self.assertRaisesRegex(ValueError, "experiment_id幂等冲突"):
            self.record(outcome="FAILED")
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        self.assertEqual(self.inventory.seal("momentum", now=NOW).experiment_count, 1)

    def test_concurrent_duplicate_submission_is_exactly_once_in_both_registries(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.record(), range(8)))
        self.assertTrue(all(item.latest_experiment_id == "trial-1" for item in results))
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        self.assertEqual(self.inventory.seal("momentum", now=NOW).experiment_count, 1)

    def test_inventory_parity_check_detects_unmirrored_algorithm_trial(self):
        self.algorithm.record_experiment(
            "candidate-1", experiment_id="unmirrored-trial",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, result={"candidate_id":"candidate-1","outcome":"SUCCEEDED"},
            created_by="runner-a", created_at=NOW,
        )
        with self.assertRaisesRegex(PermissionError, "缺少持久化STARTED事件"):
            self.recorder.verify_family_inventory_parity("momentum")

    def test_inventory_parity_binds_started_at_to_durable_start_event(self):
        started = NOW - timedelta(minutes=5)
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="tampered-start-time",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=started,
        )
        self.recorder.record_completed(
            "candidate-1", family_id="momentum", experiment_id="tampered-start-time",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, result={"sharpe": 1.0}, outcome="SUCCEEDED",
            artifact_sha256=H, created_by="runner-a", started_at=started,
            finished_at=NOW,
        )
        self.recorder._complete_start("tampered-start-time", NOW)
        with sqlite3.connect(self.inventory.database) as db:
            db.execute("DROP TRIGGER experiment_inventory_no_update")
            row = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE experiment_id=?",
                ("tampered-start-time",),
            ).fetchone()
            payload = json.loads(row[0])
            payload["started_at"] = (started + timedelta(seconds=1)).isoformat()
            db.execute(
                "UPDATE experiment_inventory SET canonical_json=? WHERE experiment_id=?",
                (json.dumps(payload, sort_keys=True, separators=(",", ":")), "tampered-start-time"),
            )
        with self.assertRaisesRegex(PermissionError, "库存与算法研究记录不一致"):
            self.recorder.verify_family_inventory_parity("momentum")

    def test_inventory_parity_rejects_incomplete_durable_start_event(self):
        started = NOW - timedelta(minutes=5)
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="incomplete-start",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=started,
        )
        self.recorder.record_completed(
            "candidate-1", family_id="momentum", experiment_id="incomplete-start",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, result={"sharpe": 1.0}, outcome="SUCCEEDED",
            artifact_sha256=H, created_by="runner-a", started_at=started,
            finished_at=NOW,
        )
        with self.assertRaisesRegex(PermissionError, "STARTED日志尚未完成"):
            self.recorder.verify_family_inventory_parity("momentum")
        self.recorder._complete_start("incomplete-start", NOW)
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)

    def test_artifact_hash_must_match_registered_algorithm_code(self):
        with self.assertRaisesRegex(ValueError, "artifact_sha256"):
            self.record(artifact_sha256="d" * 64)
        self.assertIsNone(self.algorithm.get("candidate-1").latest_experiment_id)

    def test_unstarted_completion_requires_explicit_legacy_opt_in(self):
        with self.assertRaisesRegex(PermissionError, "显式声明allow_unstarted_legacy"):
            self.recorder.record_completed(
                "candidate-1", family_id="momentum", experiment_id="legacy-no-start",
                dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
                config_sha256=C, result={"sharpe": 1.0}, outcome="SUCCEEDED",
                artifact_sha256=H, created_by="runner-a", started_at=NOW,
                finished_at=NOW + timedelta(seconds=1),
            )
        self.assertEqual(self.inventory.list_active_runs("momentum"), ())
        self.record(experiment_id="legacy-explicit")
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)

    def test_completion_is_bound_to_start_payload_and_persists_context(self):
        context = {
            "queue_job_id": "job-context",
            "worker_id": "worker-context",
            "dataset_provenance_signature": "trusted-signature",
        }
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="bound-completion",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=NOW, execution_context=context,
        )
        with self.assertRaisesRegex(ValueError, "config_sha256"):
            self.recorder.record_completed(
                "candidate-1", family_id="momentum", experiment_id="bound-completion",
                dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
                config_sha256=B, result={"sharpe": 1.2}, outcome="SUCCEEDED",
                artifact_sha256=H, created_by="runner-a", started_at=NOW,
                finished_at=NOW + timedelta(minutes=1),
            )
        self.assertEqual(len(self.inventory.list_active_runs("momentum")), 1)
        self.recorder.record_completed(
            "candidate-1", family_id="momentum", experiment_id="bound-completion",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, result={"sharpe": 1.2}, outcome="SUCCEEDED",
            artifact_sha256=H, created_by="runner-a", started_at=NOW,
            finished_at=NOW + timedelta(minutes=1),
        )
        with sqlite3.connect(self.algorithm.database) as db:
            result_json = db.execute(
                "SELECT result_json FROM algorithm_experiments WHERE experiment_id=?",
                ("bound-completion",),
            ).fetchone()[0]
        import json
        self.assertEqual(json.loads(result_json)["_experiment_execution_context"], context)
        self.assertEqual(self.inventory.list_active_runs("momentum"), ())

    def test_active_runner_lease_prevents_concurrent_family_seal(self):
        moments = iter((NOW, NOW + timedelta(seconds=2)))
        def execute():
            with self.assertRaisesRegex(PermissionError, "活跃运行"):
                self.inventory.seal("momentum", now=NOW + timedelta(seconds=1))
            return {"sharpe": 1.0}
        self.recorder.run_experiment(
            "candidate-1", execute=execute, clock=lambda: next(moments),
            family_id="momentum", experiment_id="active-seal-race",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
        )
        self.assertEqual(self.inventory.list_active_runs("momentum"), ())
        self.assertEqual(self.inventory.seal(
            "momentum", now=NOW + timedelta(seconds=3),
        ).experiment_count, 1)

    def test_recovery_can_finalize_start_marker_after_inventory_family_is_sealed(self):
        started = NOW - timedelta(minutes=10)
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="sealed-finalize",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=started,
        )
        self.recorder.record_completed(
            "candidate-1", family_id="momentum", experiment_id="sealed-finalize",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, result={"sharpe": 1.2}, outcome="SUCCEEDED",
            artifact_sha256=H, created_by="runner-a", started_at=started,
            finished_at=NOW,
        )
        self.inventory.seal("momentum", now=NOW + timedelta(minutes=1))
        self.assertEqual(
            self.recorder.recover_abandoned(
                now=NOW + timedelta(minutes=2),
                minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            ),
            (),
        )
        self.assertEqual(self.recorder.get_start_event("sealed-finalize")["status"], "COMPLETED")
        self.assertEqual(self.inventory.get_sealed("momentum").experiment_count, 1)

    def test_orphaned_active_slot_recovery_requires_confirmed_process_exit(self):
        self.inventory.begin_run(
            "momentum", "orphan-before-start",
            started_at=NOW - timedelta(minutes=10),
            context={"queue_job_id": "job-orphan", "worker_id": "worker-a"},
        )
        self.assertEqual(
            self.recorder.recover_orphaned_active_runs(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: True,
            ),
            (),
        )
        self.assertEqual(
            self.recorder.recover_orphaned_active_runs(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: 0,
            ),
            (),
        )
        self.assertEqual(
            self.recorder.recover_orphaned_active_runs(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            ),
            ("orphan-before-start",),
        )
        self.assertEqual(self.inventory.list_active_runs(), ())
        self.assertEqual(
            [event["action"] for event in self.inventory.run_events("orphan-before-start")],
            ["STARTED", "CANCELLED_BEFORE_START"],
        )

    def test_sealed_family_rejects_new_runner_start_before_execution(self):
        self.record()
        self.assertFalse(self.inventory.is_sealed("momentum"))
        self.inventory.seal("momentum", now=NOW + timedelta(minutes=1))
        self.assertTrue(self.inventory.is_sealed("momentum"))
        executed = []
        with self.assertRaisesRegex(PermissionError, "实验族已封存"):
            self.recorder.run_experiment(
                "candidate-1", execute=lambda: executed.append(True) or {"sharpe": 1.0},
                clock=lambda: NOW + timedelta(minutes=2),
                family_id="momentum", experiment_id="after-seal",
                dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
                config_sha256=C, artifact_sha256=H, created_by="runner-a",
            )
        self.assertEqual(executed, [])
        with sqlite3.connect(self.algorithm.database) as db:
            row = db.execute(
                "SELECT 1 FROM research_experiment_starts WHERE experiment_id=?",
                ("after-seal",),
            ).fetchone()
        self.assertIsNone(row)

    def test_runner_persists_start_event_before_calling_experiment_body(self):
        moments = iter((NOW - timedelta(minutes=1), NOW))
        def execute():
            with sqlite3.connect(self.algorithm.database) as db:
                row = db.execute(
                    "SELECT status FROM research_experiment_starts WHERE experiment_id=?",
                    ("durable-start",),
                ).fetchone()
            self.assertEqual(row[0], "STARTED")
            return {"sharpe": 1.0}
        self.recorder.run_experiment(
            "candidate-1", execute=execute, clock=lambda: next(moments),
            family_id="momentum", experiment_id="durable-start",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            execution_context={"worker_id": "runner-a", "attempt": 1},
        )
        with sqlite3.connect(self.algorithm.database) as db:
            row = db.execute(
                "SELECT status,completed_at FROM research_experiment_starts WHERE experiment_id=?",
                ("durable-start",),
            ).fetchone()
        self.assertEqual(row[0], "COMPLETED")
        self.assertIsNotNone(row[1])
        event = self.recorder.get_start_event("durable-start")
        self.assertEqual(event["payload"]["execution_context"],
            {"attempt": 1, "worker_id": "runner-a"})

    def test_pending_start_blocks_duplicate_runner_execution(self):
        started = NOW - timedelta(minutes=1)
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="pending-replay",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=started,
        )
        executed = []
        moments = iter((started, NOW))
        with self.assertRaisesRegex(RuntimeError, "禁止重复执行"):
            self.recorder.run_experiment(
                "candidate-1", execute=lambda: executed.append(True) or {"sharpe": 1.0},
                clock=lambda: next(moments), family_id="momentum",
                experiment_id="pending-replay", dataset_sha256=B,
                dataset_cutoff=NOW - timedelta(hours=1), config_sha256=C,
                artifact_sha256=H, created_by="runner-a",
            )
        self.assertEqual(executed, [])
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 0)

    def test_recovery_requires_literal_not_running_and_records_abandoned(self):
        started = NOW - timedelta(minutes=10)
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="crashed-trial",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=started,
        )
        self.assertEqual(
            self.recorder.recover_abandoned(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: True,
            ),
            (),
        )
        self.assertEqual(
            self.recorder.recover_abandoned(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            ),
            ("crashed-trial",),
        )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        with sqlite3.connect(self.inventory.database) as db:
            row = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE experiment_id=?",
                ("crashed-trial",),
            ).fetchone()
        self.assertEqual(json.loads(row[0])["outcome"], "ABANDONED")
        self.assertEqual(
            self.recorder.recover_abandoned(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            ),
            (),
        )

    def test_recovery_resumes_algorithm_record_after_inventory_mirror_outage(self):
        original = self.inventory.complete_run
        def fail_once(entry):
            self.inventory.complete_run = original
            raise OSError("temporary mirror outage")
        self.inventory.complete_run = fail_once
        started = NOW - timedelta(minutes=10)
        moments = iter((started, NOW))
        executions = []
        with self.assertRaises(ExperimentInventorySyncError):
            self.recorder.run_experiment(
                "candidate-1",
                execute=lambda: executions.append(True) or {"sharpe": 1.3},
                clock=lambda: next(moments), family_id="momentum",
                experiment_id="mirror-recovery", dataset_sha256=B,
                dataset_cutoff=NOW - timedelta(hours=1), config_sha256=C,
                artifact_sha256=H, created_by="runner-a",
            )
        self.assertEqual(executions, [True])
        self.assertEqual(
            self.recorder.recover_abandoned(
                now=NOW + timedelta(minutes=1),
                minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            ),
            (),
        )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        self.assertEqual(self.inventory.list_active_runs("momentum"), ())
        with sqlite3.connect(self.algorithm.database) as db:
            status = db.execute(
                "SELECT status FROM research_experiment_starts WHERE experiment_id=?",
                ("mirror-recovery",),
            ).fetchone()[0]
        self.assertEqual(status, "COMPLETED")
        self.assertEqual(executions, [True])

    def test_concurrent_abandoned_recovery_is_idempotent(self):
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="concurrent-crash",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=NOW - timedelta(minutes=10),
        )
        def recover(_):
            return self.recorder.recover_abandoned(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            )
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(recover, range(4)))
        self.assertTrue(all(isinstance(item, tuple) for item in results))
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        self.assertEqual(len(self.inventory.list_active_runs("momentum")), 0)
        with sqlite3.connect(self.inventory.database) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM experiment_inventory WHERE experiment_id=?",
                ("concurrent-crash",),
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_start_journal_identity_is_immutable_and_completion_is_one_way(self):
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="immutable-start",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=NOW - timedelta(minutes=10),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            with sqlite3.connect(self.algorithm.database) as db:
                db.execute(
                    "UPDATE research_experiment_starts SET payload_json='{}' WHERE experiment_id=?",
                    ("immutable-start",),
                )
        with self.assertRaises(sqlite3.IntegrityError):
            with sqlite3.connect(self.algorithm.database) as db:
                db.execute(
                    "DELETE FROM research_experiment_starts WHERE experiment_id=?",
                    ("immutable-start",),
                )
        self.recorder.recover_abandoned(
            now=NOW, minimum_age=timedelta(minutes=5),
            is_running=lambda _: False,
        )
        with self.assertRaises(sqlite3.IntegrityError):
            with sqlite3.connect(self.algorithm.database) as db:
                db.execute(
                    "UPDATE research_experiment_starts SET status='STARTED',completed_at=NULL "
                    "WHERE experiment_id=?",
                    ("immutable-start",),
                )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)

    def test_recovery_refuses_ambiguous_process_state(self):
        self.recorder.start_experiment(
            "candidate-1", family_id="momentum", experiment_id="unknown-state",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
            started_at=NOW - timedelta(minutes=10),
        )
        # A non-literal False must never be interpreted as process death.
        self.assertEqual(
            self.recorder.recover_abandoned(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: 0,
            ),
            (),
        )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 0)

    def test_backtest_entrypoint_records_bounded_metrics_and_normalizes_infinite_profit_factor(self):
        class FakeBacktester:
            def run(self, bars, orders):
                self.received = (bars, orders)
                return SimpleNamespace(
                    initial_cash=100000.0, final_asset=101250.0,
                    net_return=0.0125, trade_count=3, win_rate=1.0,
                    profit_factor=float("inf"), max_drawdown=0.01,
                    total_fees=25.0, total_slippage_cost=10.0,
                    rejected_orders={"suspended": 1}, closed_trade_count=2,
                    realized_pnl=1250.0,
                )
        engine = FakeBacktester()
        moments = iter((NOW - timedelta(minutes=1), NOW))
        result = self.recorder.run_backtest(
            "candidate-1", backtester=engine, bars=[{"bar": 1}, {"bar": 2}],
            orders=[{"order": 1}], clock=lambda: next(moments),
            family_id="momentum", experiment_id="backtest-captured",
            dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
            config_sha256=C, artifact_sha256=H, created_by="runner-a",
        )
        self.assertEqual(engine.received, (({"bar": 1}, {"bar": 2}), ({"order": 1},)))
        self.assertIsNone(result["profit_factor"])
        self.assertEqual(result["profit_factor_status"], "NO_GROSS_LOSS")
        self.assertEqual(result["input_bar_count"], 2)
        self.assertEqual(result["input_order_count"], 1)
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)

    def test_backtest_rejects_semantically_invalid_metrics_and_records_failure(self):
        class InvalidBacktester:
            def run(self, bars, orders):
                return SimpleNamespace(
                    initial_cash=100000.0, final_asset=101000.0,
                    net_return=0.01, trade_count=1, win_rate=1.5,
                    profit_factor=1.0, max_drawdown=0.01,
                    total_fees=10.0, total_slippage_cost=1.0,
                    rejected_orders={}, closed_trade_count=1, realized_pnl=1000.0,
                )
        moments = iter((NOW - timedelta(minutes=1), NOW))
        with self.assertRaisesRegex(ValueError, "胜率和最大回撤"):
            self.recorder.run_backtest(
                "candidate-1", backtester=InvalidBacktester(), bars=[{"bar": 1}],
                orders=[{"order": 1}], clock=lambda: next(moments),
                family_id="momentum", experiment_id="backtest-invalid-metrics",
                dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
                config_sha256=C, artifact_sha256=H, created_by="runner-a",
            )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        with sqlite3.connect(self.inventory.database) as db:
            row = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE experiment_id=?",
                ("backtest-invalid-metrics",),
            ).fetchone()
        self.assertEqual(json.loads(row[0])["outcome"], "FAILED")

    def test_runner_wrapper_records_success_before_returning_result(self):
        moments = iter((NOW - timedelta(minutes=1), NOW))
        result = self.recorder.run_experiment(
            "candidate-1", execute=lambda: {"sharpe": 1.1},
            clock=lambda: next(moments), family_id="momentum",
            experiment_id="runner-success", dataset_sha256=B,
            dataset_cutoff=NOW - timedelta(hours=1), config_sha256=C,
            artifact_sha256=H, created_by="runner-a",
        )
        self.assertEqual(result, {"sharpe": 1.1})
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)

    def test_runner_wrapper_records_failure_then_reraises_original_exception(self):
        moments = iter((NOW - timedelta(minutes=1), NOW))
        def fail():
            raise RuntimeError("synthetic runner failure")
        with self.assertRaisesRegex(RuntimeError, "synthetic runner failure"):
            self.recorder.run_experiment(
                "candidate-1", execute=fail, clock=lambda: next(moments),
                family_id="momentum", experiment_id="runner-failure",
                dataset_sha256=B, dataset_cutoff=NOW - timedelta(hours=1),
                config_sha256=C, artifact_sha256=H, created_by="runner-a",
            )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)
        with sqlite3.connect(self.inventory.database) as db:
            row = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE family_id=? AND experiment_id=?",
                ("momentum", "runner-failure"),
            ).fetchone()
        self.assertEqual(json.loads(row[0])["outcome"], "FAILED")

    def test_runner_wrapper_records_non_mapping_result_as_failed(self):
        moments = iter((NOW - timedelta(minutes=1), NOW))
        with self.assertRaisesRegex(TypeError, "失败结果已登记"):
            self.recorder.run_experiment(
                "candidate-1", execute=lambda: [1, 2, 3],
                clock=lambda: next(moments), family_id="momentum",
                experiment_id="runner-invalid-result", dataset_sha256=B,
                dataset_cutoff=NOW - timedelta(hours=1), config_sha256=C,
                artifact_sha256=H, created_by="runner-a",
            )
        self.assertEqual(self.recorder.verify_family_inventory_parity("momentum"), 1)

    def test_legacy_import_also_rejects_future_dataset_cutoff(self):
        with self.assertRaisesRegex(ValueError, "不得晚于实验开始时间"):
            self.recorder.record_completed(
                "candidate-1", family_id="momentum", experiment_id="legacy-future-cutoff",
                dataset_sha256=B, dataset_cutoff=NOW + timedelta(seconds=1),
                config_sha256=C, result={"sharpe": 1.0}, outcome="SUCCEEDED",
                artifact_sha256=H, created_by="runner-a", started_at=NOW,
                finished_at=NOW + timedelta(minutes=1), allow_unstarted_legacy=True,
            )
        self.assertIsNone(self.algorithm.get("candidate-1").latest_experiment_id)
        self.assertEqual(self.inventory.list_active_runs("momentum"), ())

    def test_start_rejects_dataset_cutoff_after_trial_start(self):
        with self.assertRaisesRegex(ValueError, "不得晚于实验开始时间"):
            self.recorder.start_experiment(
                "candidate-1", family_id="momentum", experiment_id="future-cutoff",
                dataset_sha256=B, dataset_cutoff=NOW + timedelta(seconds=1),
                config_sha256=C, artifact_sha256=H, created_by="runner-a",
                started_at=NOW,
            )
        self.assertEqual(self.inventory.list_active_runs("momentum"), ())
        with sqlite3.connect(self.algorithm.database) as db:
            row = db.execute(
                "SELECT 1 FROM research_experiment_starts WHERE experiment_id=?",
                ("future-cutoff",),
            ).fetchone()
        self.assertIsNone(row)

    def test_naive_dataset_cutoff_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "dataset_cutoff必须带时区"):
            self.recorder.record_completed(
                "candidate-1", family_id="momentum", experiment_id="naive-cutoff",
                dataset_sha256=B, dataset_cutoff=datetime(2026, 12, 24, 8),
                config_sha256=C, result={"sharpe": 1.0}, outcome="SUCCEEDED",
                artifact_sha256=H, created_by="runner-a", started_at=NOW,
                finished_at=NOW + timedelta(minutes=1), allow_unstarted_legacy=True,
            )
        self.assertIsNone(self.algorithm.get("candidate-1").latest_experiment_id)

    def test_invalid_time_or_outcome_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "outcome"):
            self.record(outcome="UNKNOWN")
        with self.assertRaisesRegex(ValueError, "finished_at"):
            self.record(finished_at=NOW - timedelta(minutes=10))


if __name__ == "__main__":
    unittest.main()

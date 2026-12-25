"""Fail-closed bridge from algorithm experiment records to family inventory.

This adapter records a completed experiment in AlgorithmResearchRegistry and
then mirrors its immutable identity into AppendOnlyExperimentRegistry. The two
SQLite stores are NOT one atomic transaction: if mirroring fails, callers must
retry the same experiment ID and must not seal/attest the family until sync
succeeds. This is an integration seam, not proof that every upstream trial ran.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3
from typing import Callable, Mapping

from .algorithm_research import AlgorithmResearchRegistry, _text, _time
from .dataset_provenance import SignedDatasetManifest
from .experiment_registry import (
    AppendOnlyExperimentRegistry,
    ExperimentInventoryEntry,
)


class ExperimentInventorySyncError(RuntimeError):
    """The experiment was recorded, but family inventory mirroring must be retried."""

    def __init__(self, experiment_id: str):
        self.experiment_id = experiment_id
        super().__init__(
            f"实验{experiment_id}已写入算法研究库，但实验族库存同步失败；"
            "必须使用相同experiment_id重试，成功同步前禁止封存或签发完整性证明"
        )


class ResearchExperimentRecorder:
    """Explicit opt-in adapter for synchronizing completed algorithm experiments."""

    def __init__(
        self,
        algorithm_registry: AlgorithmResearchRegistry,
        inventory_registry: AppendOnlyExperimentRegistry,
    ) -> None:
        if not isinstance(algorithm_registry, AlgorithmResearchRegistry):
            raise TypeError("algorithm_registry类型无效")
        if not isinstance(inventory_registry, AppendOnlyExperimentRegistry):
            raise TypeError("inventory_registry类型无效")
        self.algorithm_registry = algorithm_registry
        self.inventory_registry = inventory_registry
        # Durable start journal lives beside the algorithm registry. A STARTED
        # row is committed before user code executes, so process loss is visible.
        with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS research_experiment_starts (
                    experiment_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('STARTED','COMPLETED')),
                    started_at TEXT NOT NULL,
                    completed_at TEXT
                );
                CREATE TRIGGER IF NOT EXISTS research_experiment_starts_insert_guard
                BEFORE INSERT ON research_experiment_starts
                WHEN NEW.status != 'STARTED' OR NEW.completed_at IS NOT NULL
                BEGIN SELECT RAISE(ABORT,'experiment start journal must begin STARTED'); END;
                CREATE TRIGGER IF NOT EXISTS research_experiment_starts_identity_no_update
                BEFORE UPDATE OF experiment_id,payload_json,started_at
                ON research_experiment_starts
                BEGIN SELECT RAISE(ABORT,'experiment start identity is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS research_experiment_starts_transition_guard
                BEFORE UPDATE ON research_experiment_starts
                WHEN OLD.status != 'STARTED' OR NEW.status != 'COMPLETED'
                     OR OLD.completed_at IS NOT NULL OR NEW.completed_at IS NULL
                BEGIN SELECT RAISE(ABORT,'experiment start journal permits only STARTED to COMPLETED'); END;
                CREATE TRIGGER IF NOT EXISTS research_experiment_starts_no_delete
                BEFORE DELETE ON research_experiment_starts
                BEGIN SELECT RAISE(ABORT,'experiment start journal is retained for audit'); END;
            """)

    def start_experiment(
        self, candidate_id: str, *, family_id: str, experiment_id: str,
        dataset_sha256: str, dataset_cutoff: datetime, config_sha256: str,
        artifact_sha256: str, created_by: str, started_at: datetime,
        execution_context: Mapping | None = None,
    ) -> bool:
        candidate = self.algorithm_registry.get(candidate_id)
        if candidate.family != family_id or candidate.code_sha256 != artifact_sha256:
            raise ValueError("实验开始事件与已登记候选或代码摘要不一致")
        if not isinstance(started_at, datetime) or started_at.tzinfo is None or started_at.utcoffset() is None:
            raise ValueError("started_at必须为带时区datetime")
        if (not isinstance(dataset_cutoff, datetime)
                or dataset_cutoff.tzinfo is None or dataset_cutoff.utcoffset() is None):
            raise ValueError("dataset_cutoff必须为带时区datetime")
        if dataset_cutoff > started_at:
            raise ValueError("实验数据截止时间不得晚于实验开始时间，防止研究前视偏差")
        # Reuse the registry's strict canonical validators before persisting.
        from .algorithm_research import _hash, _text, _time
        payload = {
            "candidate_id": _text(candidate_id, "candidate_id", 128),
            "family_id": _text(family_id, "family_id", 128),
            "experiment_id": _text(experiment_id, "experiment_id", 128),
            "dataset_sha256": _hash(dataset_sha256, "dataset_sha256"),
            "dataset_cutoff": _time(dataset_cutoff, "dataset_cutoff"),
            "config_sha256": _hash(config_sha256, "config_sha256"),
            "artifact_sha256": _hash(artifact_sha256, "artifact_sha256"),
            "created_by": _text(created_by, "created_by", 128),
            "started_at": _time(started_at, "started_at"),
        }
        if execution_context is None:
            context = {}
        elif not isinstance(execution_context, Mapping):
            raise ValueError("execution_context必须为映射")
        else:
            context = dict(execution_context)
        if (len(context) > 16 or any(
                not isinstance(key, str) or not key or len(key) > 64
                or any(ord(char) < 32 or ord(char) == 127 for char in key)
                or not isinstance(value, (str, int, float, bool, type(None)))
                or (isinstance(value, str) and (
                    len(value) > 512
                    or any(ord(char) < 32 or ord(char) == 127 for char in value)
                ))
                for key, value in context.items()
        )):
            raise ValueError("execution_context仅允许有限数量的标量元数据字段")
        try:
            context_json = json.dumps(
                context, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("execution_context必须为可规范化的有限JSON标量映射") from exc
        if len(context_json) > 4096:
            raise ValueError("execution_context超过长度限制")
        payload["execution_context"] = json.loads(context_json)
        eid = payload["experiment_id"]
        family = payload["family_id"]
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        active_created = self.inventory_registry.begin_run(
            family, eid, started_at=started_at,
            context=payload["execution_context"],
        )
        if active_created is not True:
            raise RuntimeError("实验族已有相同实验ID的活跃租约；禁止重复执行，须先恢复")
        try:
            with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
                db.execute("BEGIN IMMEDIATE")
                prior = db.execute(
                    "SELECT payload_json,status FROM research_experiment_starts WHERE experiment_id=?",
                    (eid,),
                ).fetchone()
                if prior:
                    if prior[0] != encoded:
                        db.rollback()
                        raise ValueError("experiment_id开始事件幂等冲突")
                    if prior[1] == "COMPLETED":
                        db.rollback()
                        raise ValueError("已完成的experiment_id不得重新启动")
                    db.rollback()
                    raise RuntimeError("已有持久化开始事件但缺少活动租约；须先执行恢复")
                already_recorded = db.execute(
                    "SELECT 1 FROM algorithm_experiments WHERE experiment_id=?",
                    (eid,),
                ).fetchone()
                if already_recorded:
                    db.rollback()
                    raise ValueError("experiment_id已有完成记录；禁止重复执行，请先恢复库存同步")
                db.execute(
                    "INSERT INTO research_experiment_starts(experiment_id,payload_json,status,started_at) VALUES(?,?,'STARTED',?)",
                    (eid, encoded, payload["started_at"]),
                )
                db.commit()
        except Exception:
            # This process has not entered user experiment code yet, so its
            # newly acquired inventory slot can be safely released.
            self.inventory_registry.cancel_run(
                eid, family_id=family, confirmed_not_running=True,
            )
            raise
        return True

    def get_start_event(self, experiment_id: str) -> Mapping:
        """Return durable start metadata for an external process/lease authority."""
        from .algorithm_research import _text
        eid = _text(experiment_id, "experiment_id", 128)
        with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
            row = db.execute(
                "SELECT payload_json,status,started_at,completed_at FROM research_experiment_starts WHERE experiment_id=?",
                (eid,),
            ).fetchone()
        if row is None:
            raise KeyError("实验开始事件不存在")
        return {
            "experiment_id": eid,
            "payload": json.loads(row[0]),
            "status": row[1],
            "started_at": row[2],
            "completed_at": row[3],
        }

    def _complete_start(self, experiment_id: str, completed_at: datetime) -> None:
        from .algorithm_research import _time
        stamp = _time(completed_at, "completed_at")
        with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status FROM research_experiment_starts WHERE experiment_id=?",
                (experiment_id,),
            ).fetchone()
            if row is None:
                db.rollback()
                raise PermissionError("缺少持久化实验开始事件")
            if row[0] == "COMPLETED":
                db.commit()
                return
            db.execute(
                "UPDATE research_experiment_starts SET status='COMPLETED',completed_at=? WHERE experiment_id=?",
                (stamp, experiment_id),
            )
            db.commit()

    def dataset_provenance_for_candidate(
        self, candidate_id: str, *,
        verifier: Callable[[str, bytes, str], bool],
        trusted_providers: frozenset[str],
        as_of: datetime,
    ) -> SignedDatasetManifest:
        """Recover one verified, consistent dataset manifest across all candidate trials.

        This is the bridge used when attaching queue-produced evidence to the
        research-governance candidate before ranking/admission. Mixed snapshots
        or legacy trials without signed start context fail closed.
        """
        cid = _text(candidate_id, "candidate_id", 128)
        if not callable(verifier):
            raise TypeError("verifier必须为可调用的独立签名验证器")
        if not isinstance(trusted_providers, frozenset) or not trusted_providers:
            raise ValueError("trusted_providers必须为非空frozenset")
        if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ValueError("as_of必须为带时区datetime")
        with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT experiment_id,dataset_sha256,result_json FROM algorithm_experiments WHERE candidate_id=? ORDER BY created_at,experiment_id",
                (cid,),
            ).fetchall()
        if not rows:
            raise ValueError("候选尚无已登记实验，无法取得数据来源证明")
        selected = None
        selected_digest = None
        required_fields = (
            "dataset_provenance_provider_id",
            "dataset_provenance_dataset_id",
            "dataset_provenance_snapshot_id",
            "dataset_provenance_dataset_sha256",
            "dataset_provenance_schema_sha256",
            "dataset_provenance_retrieved_at",
            "dataset_provenance_available_through",
            "dataset_provenance_signer_key_id",
            "dataset_provenance_signature",
            "dataset_provenance_manifest_sha256",
        )
        for row in rows:
            try:
                result_payload = json.loads(row["result_json"])
                context = result_payload["_experiment_execution_context"]
                if not isinstance(context, Mapping) or any(
                    not isinstance(context.get(key), str) or not context[key]
                    for key in required_fields
                ):
                    raise ValueError("实验缺少完整签名数据来源开始上下文")
                manifest = SignedDatasetManifest(
                    provider_id=context["dataset_provenance_provider_id"],
                    dataset_id=context["dataset_provenance_dataset_id"],
                    snapshot_id=context["dataset_provenance_snapshot_id"],
                    dataset_sha256=context["dataset_provenance_dataset_sha256"],
                    schema_sha256=context["dataset_provenance_schema_sha256"],
                    retrieved_at=datetime.fromisoformat(context["dataset_provenance_retrieved_at"]),
                    available_through=datetime.fromisoformat(context["dataset_provenance_available_through"]),
                    signer_key_id=context["dataset_provenance_signer_key_id"],
                    signature=context["dataset_provenance_signature"],
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise PermissionError("候选实验缺少可验证的签名数据来源证明") from exc
            if manifest.dataset_sha256 != row["dataset_sha256"]:
                raise PermissionError("实验数据摘要与签名数据来源证明不匹配")
            if manifest.manifest_sha256 != context["dataset_provenance_manifest_sha256"]:
                raise PermissionError("实验签名数据来源证明摘要不匹配")
            if not manifest.verify(
                    verifier, expected_dataset_sha256=row["dataset_sha256"],
                    as_of=as_of, allowed_providers=trusted_providers):
                raise PermissionError("候选实验签名数据来源证明验证失败")
            if selected_digest is None:
                selected, selected_digest = manifest, manifest.manifest_sha256
            elif manifest.manifest_sha256 != selected_digest:
                raise PermissionError("候选实验使用了多个数据快照，不能绑定单一ResearchCandidate数据证明")
        return selected

    def recover_orphaned_active_runs(
        self, *, now: datetime, minimum_age: object,
        is_running: Callable[[str], bool],
    ) -> tuple[str, ...]:
        """Release inventory slots acquired before a durable algorithm STARTED event.

        Such a process cannot yet have entered user experiment code. Release still
        requires age gating and a literal False from an external liveness authority.
        """
        from datetime import timedelta
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now必须为带时区datetime")
        if not isinstance(minimum_age, timedelta) or minimum_age.total_seconds() <= 0:
            raise ValueError("minimum_age必须为正timedelta")
        if not callable(is_running):
            raise TypeError("is_running必须为可调用的进程状态验证器")
        cutoff = now.astimezone().timestamp() - minimum_age.total_seconds()
        recovered = []
        for active in self.inventory_registry.list_active_runs():
            if datetime.fromisoformat(active["started_at"]).timestamp() > cutoff:
                continue
            try:
                self.get_start_event(active["experiment_id"])
            except KeyError:
                running = is_running(active["experiment_id"])
                if running is not False:
                    continue
                self.inventory_registry.cancel_run(
                    active["experiment_id"], family_id=active["family_id"],
                    confirmed_not_running=True,
                )
                recovered.append(active["experiment_id"])
        return tuple(recovered)

    def recover_abandoned(
        self, *, now: datetime, minimum_age: object,
        is_running: Callable[[str], bool],
    ) -> tuple[str, ...]:
        """Record only starts independently confirmed not running.

        A timeout alone never proves process death. The caller must provide a
        process/lease authority and return the literal False for each ID.
        """
        from datetime import timedelta
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now必须为带时区datetime")
        if not isinstance(minimum_age, timedelta) or minimum_age.total_seconds() <= 0:
            raise ValueError("minimum_age必须为正timedelta")
        if not callable(is_running):
            raise TypeError("is_running必须为可调用的进程状态验证器")
        cutoff = now.astimezone().timestamp() - minimum_age.total_seconds()
        with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
            rows = db.execute(
                "SELECT experiment_id,payload_json,started_at FROM research_experiment_starts WHERE status='STARTED' ORDER BY started_at,experiment_id"
            ).fetchall()
        recovered = []
        for experiment_id, encoded, started_at in rows:
            if datetime.fromisoformat(started_at).timestamp() > cutoff:
                continue
            running = is_running(experiment_id)
            if running is not False:
                continue
            payload = json.loads(encoded)
            # A completed algorithm row may exist if the process died between
            # the algorithm write and the journal completion marker. Verify the
            # mirror first; never relabel such a row as ABANDONED.
            with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
                existing = db.execute(
                    "SELECT 1 FROM algorithm_experiments WHERE experiment_id=?",
                    (experiment_id,),
                ).fetchone()
            if existing:
                # Resume an interrupted cross-database mirror from the immutable
                # algorithm record; never rerun the experiment body.
                with sqlite3.connect(self.algorithm_registry.database, timeout=10.0) as db:
                    recorded = db.execute(
                        "SELECT dataset_sha256,dataset_cutoff,config_sha256,result_json,created_by,created_at "
                        "FROM algorithm_experiments WHERE experiment_id=?",
                        (experiment_id,),
                    ).fetchone()
                try:
                    result_payload = json.loads(recorded[3])
                    outcome = result_payload["outcome"]
                    if result_payload.get("candidate_id") != payload["candidate_id"]:
                        raise ValueError("candidate mismatch")
                    self.record_completed(
                        payload["candidate_id"], family_id=payload["family_id"],
                        experiment_id=experiment_id,
                        dataset_sha256=recorded[0],
                        dataset_cutoff=datetime.fromisoformat(recorded[1]),
                        config_sha256=recorded[2], result=result_payload,
                        outcome=outcome, artifact_sha256=payload["artifact_sha256"],
                        created_by=recorded[4],
                        started_at=datetime.fromisoformat(payload["started_at"]),
                        finished_at=datetime.fromisoformat(recorded[5]),
                    )
                except Exception:
                    # Keep the STARTED marker for explicit operator reconciliation.
                    continue
                self._complete_start(
                    experiment_id, datetime.fromisoformat(recorded[5])
                )
                continue
            finished_at = now
            self.record_completed(
                payload["candidate_id"], family_id=payload["family_id"],
                experiment_id=experiment_id,
                dataset_sha256=payload["dataset_sha256"],
                dataset_cutoff=datetime.fromisoformat(payload["dataset_cutoff"]),
                config_sha256=payload["config_sha256"],
                result={"failure_type":"ProcessLost",
                        "failure_sha256":sha256(b"confirmed process not running").hexdigest()},
                outcome="ABANDONED", artifact_sha256=payload["artifact_sha256"],
                created_by=payload["created_by"],
                started_at=datetime.fromisoformat(payload["started_at"]),
                finished_at=finished_at,
            )
            self._complete_start(experiment_id, finished_at)
            recovered.append(experiment_id)
        return tuple(recovered)

    def record_completed(
        self,
        candidate_id: str,
        *,
        family_id: str,
        experiment_id: str,
        dataset_sha256: str,
        dataset_cutoff: datetime,
        config_sha256: str,
        result: Mapping,
        outcome: str,
        artifact_sha256: str,
        created_by: str,
        started_at: datetime,
        finished_at: datetime,
        allow_unstarted_legacy: bool = False,
    ):
        if not isinstance(allow_unstarted_legacy, bool):
            raise TypeError("allow_unstarted_legacy必须为bool")
        if not isinstance(result, Mapping):
            raise ValueError("result必须为映射")
        candidate_before = self.algorithm_registry.get(candidate_id)
        if candidate_before.family != family_id:
            raise ValueError("family_id必须与算法候选登记的family一致")
        if candidate_before.code_sha256 != artifact_sha256:
            raise ValueError("artifact_sha256必须绑定已登记的算法代码摘要")
        result_payload = dict(result)
        if (("candidate_id" in result_payload and result_payload["candidate_id"] != candidate_id)
                or ("outcome" in result_payload and result_payload["outcome"] != outcome)):
            raise ValueError("result中的candidate_id/outcome不得与本次实验身份冲突")
        try:
            start_payload = self.get_start_event(experiment_id)["payload"]
        except KeyError:
            start_payload = None
        if start_payload is None:
            if allow_unstarted_legacy is not True:
                raise PermissionError("完成实验必须绑定持久化STARTED事件；历史导入须显式声明allow_unstarted_legacy=True")
            if ("_experiment_execution_context" in result_payload
                    or "_legacy_import" in result_payload):
                raise ValueError("不得伪造缺少持久化开始事件的execution_context/legacy标记")
            result_payload["_legacy_import"] = True
        else:
            if "_legacy_import" in result_payload:
                raise ValueError("存在持久化开始事件时不得标记为legacy导入")
            expected_start = {
                "candidate_id": candidate_id,
                "family_id": family_id,
                "dataset_sha256": dataset_sha256,
                "dataset_cutoff": _time(dataset_cutoff, "dataset_cutoff"),
                "config_sha256": config_sha256,
                "artifact_sha256": artifact_sha256,
                "created_by": created_by,
                "started_at": _time(started_at, "started_at"),
            }
            for key, expected in expected_start.items():
                if start_payload.get(key) != expected:
                    raise ValueError("完成记录与持久化开始事件不匹配:" + key)
            context = start_payload.get("execution_context", {})
            if ("_experiment_execution_context" in result_payload
                    and result_payload["_experiment_execution_context"] != context):
                raise ValueError("result执行上下文与持久化开始事件不匹配")
            result_payload["_experiment_execution_context"] = context
        result_payload["candidate_id"] = candidate_id
        result_payload["outcome"] = outcome
        if not isinstance(started_at, datetime) or not isinstance(finished_at, datetime):
            raise ValueError("实验开始和结束时间必须为datetime")
        if started_at.tzinfo is None or started_at.utcoffset() is None:
            raise ValueError("started_at必须带时区")
        if finished_at.tzinfo is None or finished_at.utcoffset() is None:
            raise ValueError("finished_at必须带时区")
        if (not isinstance(dataset_cutoff, datetime)
                or dataset_cutoff.tzinfo is None or dataset_cutoff.utcoffset() is None):
            raise ValueError("dataset_cutoff必须带时区")
        if dataset_cutoff > started_at:
            raise ValueError("实验数据截止时间不得晚于实验开始时间，防止研究前视偏差")
        if finished_at < started_at:
            raise ValueError("finished_at不得早于started_at")
        if not isinstance(outcome, str) or outcome not in {"SUCCEEDED", "FAILED", "ABANDONED", "EXCLUDED"}:
            raise ValueError("outcome无效")

        # First write is idempotent by experiment_id. A failed mirror can be
        # retried safely without creating a second algorithm experiment.
        candidate = self.algorithm_registry.record_experiment(
            candidate_id,
            experiment_id=experiment_id,
            dataset_sha256=dataset_sha256,
            dataset_cutoff=dataset_cutoff,
            config_sha256=config_sha256,
            result=result_payload,
            created_by=created_by,
            created_at=finished_at,
        )
        try:
            result_json = json.dumps(
                result_payload, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
            evidence_digest = sha256(result_json.encode("utf-8")).hexdigest()
            entry = ExperimentInventoryEntry(
                family_id=family_id,
                experiment_id=experiment_id,
                outcome=outcome,
                configuration_sha256=config_sha256,
                artifact_sha256=artifact_sha256,
                evidence_sha256=evidence_digest,
                started_at=started_at,
                finished_at=finished_at,
            )
            self.inventory_registry.complete_run(entry)
        except Exception as exc:
            raise ExperimentInventorySyncError(experiment_id) from exc
        return candidate


    def run_experiment(
        self,
        candidate_id: str,
        *,
        execute: Callable[[], Mapping],
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        family_id: str,
        experiment_id: str,
        dataset_sha256: str,
        dataset_cutoff: datetime,
        config_sha256: str,
        artifact_sha256: str,
        created_by: str,
        execution_context: Mapping | None = None,
    ):
        """Execute one research trial and record success/failure before returning.

        Exceptions from the experiment body are re-raised after a FAILED record
        is mirrored. The exception message itself is not persisted; only its
        type and SHA-256 digest are recorded as failure evidence.
        """
        if not callable(execute) or not callable(clock):
            raise TypeError("execute和clock必须可调用")
        started_at = clock()
        if not isinstance(started_at, datetime) or started_at.tzinfo is None or started_at.utcoffset() is None:
            raise ValueError("runner开始时间必须为带时区datetime")
        newly_started = self.start_experiment(
            candidate_id, family_id=family_id, experiment_id=experiment_id,
            dataset_sha256=dataset_sha256, dataset_cutoff=dataset_cutoff,
            config_sha256=config_sha256, artifact_sha256=artifact_sha256,
            created_by=created_by, started_at=started_at,
            execution_context=execution_context,
        )
        if newly_started is not True:
            raise RuntimeError("该实验已有未完成的持久化开始事件；禁止重复执行，须先运行恢复流程")
        try:
            result = execute()
        except Exception as exc:
            finished_at = clock()
            if not isinstance(finished_at, datetime) or finished_at.tzinfo is None or finished_at.utcoffset() is None:
                raise ValueError("runner结束时间必须为带时区datetime") from exc
            failure_material = f"{type(exc).__name__}:{exc}".encode("utf-8", errors="replace")
            self.record_completed(
                candidate_id, family_id=family_id, experiment_id=experiment_id,
                dataset_sha256=dataset_sha256, dataset_cutoff=dataset_cutoff,
                config_sha256=config_sha256,
                result={
                    "failure_type": type(exc).__name__,
                    "failure_sha256": sha256(failure_material).hexdigest(),
                },
                outcome="FAILED", artifact_sha256=artifact_sha256,
                created_by=created_by, started_at=started_at,
                finished_at=finished_at,
            )
            self._complete_start(experiment_id, finished_at)
            raise
        finished_at = clock()
        if not isinstance(finished_at, datetime) or finished_at.tzinfo is None or finished_at.utcoffset() is None:
            raise ValueError("runner结束时间必须为带时区datetime")
        if not isinstance(result, Mapping):
            failure_material = b"runner returned a non-mapping result"
            self.record_completed(
                candidate_id, family_id=family_id, experiment_id=experiment_id,
                dataset_sha256=dataset_sha256, dataset_cutoff=dataset_cutoff,
                config_sha256=config_sha256,
                result={
                    "failure_type": "InvalidResult",
                    "failure_sha256": sha256(failure_material).hexdigest(),
                },
                outcome="FAILED", artifact_sha256=artifact_sha256,
                created_by=created_by, started_at=started_at,
                finished_at=finished_at,
            )
            self._complete_start(experiment_id, finished_at)
            raise TypeError("实验执行结果必须为映射；失败结果已登记")
        self.record_completed(
            candidate_id, family_id=family_id, experiment_id=experiment_id,
            dataset_sha256=dataset_sha256, dataset_cutoff=dataset_cutoff,
            config_sha256=config_sha256, result=result,
            outcome="SUCCEEDED", artifact_sha256=artifact_sha256,
            created_by=created_by, started_at=started_at,
            finished_at=finished_at,
        )
        self._complete_start(experiment_id, finished_at)
        return result

    def run_backtest(
        self, candidate_id: str, *, backtester: object,
        bars, orders, clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        family_id: str, experiment_id: str, dataset_sha256: str,
        dataset_cutoff: datetime, config_sha256: str, artifact_sha256: str,
        created_by: str, execution_context: Mapping | None = None,
    ) -> Mapping:
        """Run the repository's research-only backtester under durable trial capture.

        Input iterables are materialized before the STARTED event; the backtest
        itself is never repeated during recovery. Only bounded summary metrics
        are persisted, not the full equity curve or trade tape.
        """
        run = getattr(backtester, "run", None)
        if not callable(run):
            raise TypeError("backtester必须提供可调用run方法")
        bar_rows, order_rows = tuple(bars), tuple(orders)

        def execute() -> Mapping:
            report = run(bar_rows, order_rows)
            required = (
                "initial_cash", "final_asset", "net_return", "trade_count",
                "win_rate", "profit_factor", "max_drawdown", "total_fees",
                "total_slippage_cost", "rejected_orders", "closed_trade_count",
                "realized_pnl",
            )
            if any(not hasattr(report, field) for field in required):
                raise TypeError("回测报告缺少必要的汇总指标")
            from math import isfinite
            numeric = (
                "initial_cash", "final_asset", "net_return", "win_rate",
                "max_drawdown", "total_fees", "total_slippage_cost",
                "realized_pnl",
            )
            values = {}
            for field in numeric:
                value = getattr(report, field)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
                    raise ValueError("回测报告包含非有限或非数值指标:" + field)
                values[field] = value
            if values["initial_cash"] <= 0 or values["final_asset"] < 0:
                raise ValueError("回测初始资金必须为正且期末资产不得为负")
            if not 0 <= values["win_rate"] <= 1 or not 0 <= values["max_drawdown"] <= 1:
                raise ValueError("回测胜率和最大回撤必须位于[0,1]")
            if values["net_return"] < -1 or values["total_fees"] < 0 or values["total_slippage_cost"] < 0:
                raise ValueError("回测收益、费用或滑点成本超出有效范围")
            profit_factor = report.profit_factor
            if isinstance(profit_factor, bool) or not isinstance(profit_factor, (int, float)):
                raise ValueError("profit_factor必须为数值")
            if not (isfinite(profit_factor) or profit_factor == float("inf")) or profit_factor < 0:
                raise ValueError("profit_factor不得为负数、NaN或负无穷")
            rejected = report.rejected_orders
            if not isinstance(rejected, Mapping) or len(rejected) > 64:
                raise ValueError("rejected_orders必须为有限映射")
            rejected_summary = {}
            for key, count in rejected.items():
                if (not isinstance(key, str) or not key or len(key) > 64
                        or isinstance(count, bool) or not isinstance(count, int)
                        or count < 0):
                    raise ValueError("rejected_orders包含无效项目")
                rejected_summary[key] = count
            counts = {}
            for field in ("trade_count", "closed_trade_count"):
                value = getattr(report, field)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError("回测交易计数无效:" + field)
                counts[field] = value
            if counts["closed_trade_count"] > counts["trade_count"]:
                raise ValueError("已平仓交易数不得超过总交易数")
            return {
                "backtest_engine": type(backtester).__name__,
                **values,
                **counts,
                "profit_factor": profit_factor if isfinite(profit_factor) else None,
                "profit_factor_status": "FINITE" if isfinite(profit_factor) else "NO_GROSS_LOSS",
                "rejected_orders": dict(sorted(rejected_summary.items())),
                "input_bar_count": len(bar_rows),
                "input_order_count": len(order_rows),
            }

        return self.run_experiment(
            candidate_id, execute=execute, clock=clock, family_id=family_id,
            experiment_id=experiment_id, dataset_sha256=dataset_sha256,
            dataset_cutoff=dataset_cutoff, config_sha256=config_sha256,
            artifact_sha256=artifact_sha256, created_by=created_by,
            execution_context=execution_context,
        )

    def verify_family_inventory_parity(self, family_id: str) -> int:
        """Point-in-time parity check; it does not seal or attest the family.

        This checks recorded algorithm experiments only, not upstream runner
        completeness. The two SQLite stores are read independently, so callers
        must quiesce the runner and obtain an independent inventory barrier before
        using the result as one input to a separate sealing/attestation process.
        This method itself grants no completeness authority.
        """
        if not isinstance(family_id, str) or not family_id or family_id != family_id.strip():
            raise ValueError("family_id必须为规范非空字符串")
        with sqlite3.connect(self.algorithm_registry.database) as db:
            algorithm_rows = db.execute(
                """SELECT c.candidate_id,c.code_sha256,e.experiment_id,
                          e.dataset_sha256,e.dataset_cutoff,e.config_sha256,
                          e.result_json,e.created_by,e.created_at
                   FROM algorithm_candidates c
                   JOIN algorithm_experiments e ON e.candidate_id=c.candidate_id
                   WHERE c.family=? ORDER BY e.experiment_id""",
                (family_id,),
            ).fetchall()
            start_rows = db.execute(
                "SELECT experiment_id,payload_json,status,completed_at FROM research_experiment_starts"
            ).fetchall()
        starts = {
            experiment_id: (json.loads(payload_json), status, completed_at)
            for experiment_id, payload_json, status, completed_at in start_rows
        }
        with sqlite3.connect(self.inventory_registry.database) as db:
            inventory_rows = db.execute(
                "SELECT experiment_id,canonical_json FROM experiment_inventory "
                "WHERE family_id=? ORDER BY experiment_id",
                (family_id,),
            ).fetchall()
        expected = {}
        for (candidate_id, artifact_sha256, experiment_id, dataset_sha256,
             dataset_cutoff, config_sha256, result_json, created_by, created_at) in algorithm_rows:
            try:
                payload = json.loads(result_json)
                outcome = payload["outcome"]
                if payload["candidate_id"] != candidate_id:
                    raise ValueError
                start_record = starts.get(experiment_id)
                if start_record is None:
                    if payload.get("_legacy_import") is not True:
                        raise PermissionError("缺少持久化STARTED事件或显式legacy导入标记")
                else:
                    start_payload, start_status, start_completed_at = start_record
                    if (start_status != "COMPLETED" or start_completed_at != created_at
                            or payload.get("_legacy_import") is True):
                        raise PermissionError("实验STARTED日志尚未完成、完成时间不一致或legacy标记冲突")
                    expected_start = {
                        "candidate_id": candidate_id,
                        "family_id": family_id,
                        "experiment_id": experiment_id,
                        "dataset_sha256": dataset_sha256,
                        "dataset_cutoff": dataset_cutoff,
                        "config_sha256": config_sha256,
                        "artifact_sha256": artifact_sha256,
                        "created_by": created_by,
                    }
                    if any(start_payload.get(key) != value for key, value in expected_start.items()):
                        raise PermissionError("实验结果与持久化STARTED事件身份不一致")
                    if payload.get("_experiment_execution_context") != start_payload.get("execution_context", {}):
                        raise PermissionError("实验结果与持久化STARTED执行上下文不一致")
                    started_at = datetime.fromisoformat(start_payload["started_at"])
                    finished_at = datetime.fromisoformat(created_at)
                    if (started_at.tzinfo is None or started_at.utcoffset() is None
                            or finished_at.tzinfo is None or finished_at.utcoffset() is None
                            or finished_at < started_at):
                        raise PermissionError("实验开始/完成时间线无效")
                evidence_sha256 = sha256(result_json.encode("utf-8")).hexdigest()
            except PermissionError:
                raise
            except Exception as exc:
                raise PermissionError(
                    f"算法实验记录缺少可核验的候选/结果/开始事件状态:{experiment_id}"
                ) from exc
            expected_row = {
                "family_id": family_id,
                "experiment_id": experiment_id,
                "outcome": outcome,
                "configuration_sha256": config_sha256,
                "artifact_sha256": artifact_sha256,
                "evidence_sha256": evidence_sha256,
                "finished_at": created_at,
            }
            if start_record is not None:
                expected_row["started_at"] = started_at.astimezone(timezone.utc).isoformat()
            expected[experiment_id] = expected_row
        actual = {}
        for experiment_id, canonical_json in inventory_rows:
            try:
                actual[experiment_id] = json.loads(canonical_json)
            except Exception as exc:
                raise PermissionError("实验族库存存在不可解析记录") from exc
        if set(expected) != set(actual):
            raise PermissionError(
                "实验族库存与算法研究库的实验ID集合不一致，禁止封存"
            )
        for experiment_id, expected_row in expected.items():
            actual_row = actual[experiment_id]
            if any(actual_row.get(key) != value for key, value in expected_row.items()):
                raise PermissionError(
                    f"实验族库存与算法研究记录不一致:{experiment_id}"
                )
        return len(expected)

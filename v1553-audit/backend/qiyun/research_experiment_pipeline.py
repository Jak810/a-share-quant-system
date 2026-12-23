"""Fail-closed bridge from algorithm experiment records to family inventory.

This adapter records a completed experiment in AlgorithmResearchRegistry and
then mirrors its immutable identity into AppendOnlyExperimentRegistry. The two
SQLite stores are NOT one atomic transaction: if mirroring fails, callers must
retry the same experiment ID and must not seal/attest the family until sync
succeeds. This is an integration seam, not proof that every upstream trial ran.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
from typing import Mapping

from .algorithm_research import AlgorithmResearchRegistry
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
    ):
        if not isinstance(result, Mapping):
            raise ValueError("result必须为映射")
        if not isinstance(started_at, datetime) or not isinstance(finished_at, datetime):
            raise ValueError("实验开始和结束时间必须为datetime")
        if started_at.tzinfo is None or started_at.utcoffset() is None:
            raise ValueError("started_at必须带时区")
        if finished_at.tzinfo is None or finished_at.utcoffset() is None:
            raise ValueError("finished_at必须带时区")
        if finished_at < started_at:
            raise ValueError("finished_at不得早于started_at")
        if outcome not in {"SUCCEEDED", "FAILED", "ABANDONED", "EXCLUDED"}:
            raise ValueError("outcome无效")

        # First write is idempotent by experiment_id. A failed mirror can be
        # retried safely without creating a second algorithm experiment.
        candidate = self.algorithm_registry.record_experiment(
            candidate_id,
            experiment_id=experiment_id,
            dataset_sha256=dataset_sha256,
            dataset_cutoff=dataset_cutoff,
            config_sha256=config_sha256,
            result=result,
            created_by=created_by,
            created_at=finished_at,
        )
        try:
            result_json = json.dumps(
                dict(result), sort_keys=True, separators=(",", ":"),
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
            self.inventory_registry.register(entry)
        except Exception as exc:
            raise ExperimentInventorySyncError(experiment_id) from exc
        return candidate

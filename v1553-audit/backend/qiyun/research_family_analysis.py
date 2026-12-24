"""Sealed-family statistical analysis for recorded research trials.

This module deliberately accepts externally computed, auditable p-values and
chronologically aligned return series. It never infers statistical significance
from net returns or fabricates a return series from summary metrics.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import sqlite3
from typing import Mapping, Sequence

from .multiple_testing import (
    PValueCorrectionResult,
    PBOResult,
    adjust_p_values,
    probability_of_backtest_overfitting,
)
from .research_experiment_pipeline import ResearchExperimentRecorder


@dataclass(frozen=True)
class ResearchFamilyAnalysis:
    family_id: str
    inventory_sha256: str
    experiment_count: int
    successful_experiment_ids: tuple[str, ...]
    failed_or_excluded_experiment_ids: tuple[str, ...]
    dataset_sha256: str
    correction: PValueCorrectionResult
    pbo: PBOResult
    observation_start: date
    observation_end: date


def analyze_sealed_research_family(
    recorder: ResearchExperimentRecorder,
    *,
    family_id: str,
    p_values: Mapping[str, float],
    candidate_returns: Mapping[str, Sequence[float]],
    observation_dates: Sequence[date],
    correction_method: str = "benjamini_hochberg",
    alpha: float = 0.05,
    partitions: int = 8,
) -> ResearchFamilyAnalysis:
    """Analyze exactly the successful trials in one sealed, parity-checked family.

    p_values and candidate_returns must be keyed by the exact experiment IDs
    recorded as SUCCEEDED. P-values must come from a separately specified
    statistical test; returns must be aligned to the same ordered dates.
    All family trials must use one dataset snapshot for this first version.
    """
    if not isinstance(recorder, ResearchExperimentRecorder):
        raise TypeError("recorder类型无效")
    if not isinstance(family_id, str) or not family_id or family_id != family_id.strip():
        raise ValueError("family_id必须为规范非空字符串")
    if not isinstance(p_values, Mapping) or not isinstance(candidate_returns, Mapping):
        raise TypeError("p_values和candidate_returns必须为映射")
    if not isinstance(observation_dates, Sequence) or isinstance(observation_dates, (str, bytes)):
        raise ValueError("observation_dates必须为日期序列")
    dates = tuple(observation_dates)
    if len(dates) < 8 or any(type(value) is not date for value in dates):
        raise ValueError("观测日期必须至少8个且均为date")
    if any(right <= left for left, right in zip(dates, dates[1:])):
        raise ValueError("观测日期必须严格递增且不得重复")

    parity_count = recorder.verify_family_inventory_parity(family_id)
    sealed = recorder.inventory_registry.get_sealed(family_id)
    if parity_count != sealed.experiment_count:
        raise PermissionError("封存实验族与算法研究库数量不一致")

    with sqlite3.connect(recorder.inventory_registry.database) as db:
        rows = db.execute(
            "SELECT canonical_json FROM experiment_inventory WHERE family_id=? ORDER BY experiment_id",
            (family_id,),
        ).fetchall()
    records = [json.loads(row[0]) for row in rows]
    if len(records) != sealed.experiment_count:
        raise RuntimeError("封存实验族记录数与摘要不一致")
    successful = tuple(sorted(
        row["experiment_id"] for row in records if row["outcome"] == "SUCCEEDED"
    ))
    unsuccessful = tuple(sorted(
        row["experiment_id"] for row in records if row["outcome"] != "SUCCEEDED"
    ))
    if len(successful) < 4:
        raise ValueError("PBO分析至少需要4个成功登记的候选实验")
    if set(p_values) != set(successful):
        raise ValueError("p_values必须且只能覆盖实验族全部SUCCEEDED实验ID")
    if set(candidate_returns) != set(successful):
        raise ValueError("candidate_returns必须且只能覆盖实验族全部SUCCEEDED实验ID")

    dataset_hashes = {row["dataset_sha256"] for row in _algorithm_records(recorder, family_id)}
    if len(dataset_hashes) != 1:
        raise ValueError("当前PBO分析要求同一实验族使用同一数据快照")
    dataset_sha256 = next(iter(dataset_hashes))

    normalized_returns = []
    for experiment_id in successful:
        series = candidate_returns[experiment_id]
        if not isinstance(series, Sequence) or isinstance(series, (str, bytes)):
            raise ValueError("每个候选实验必须提供有序日收益序列")
        if len(series) != len(dates):
            raise ValueError("所有候选收益序列必须与观测日期一一对齐")
        normalized_returns.append(tuple(series))

    correction = adjust_p_values(
        dict(p_values), method=correction_method, alpha=alpha,
    )
    pbo = probability_of_backtest_overfitting(
        normalized_returns, partitions=partitions,
    )
    return ResearchFamilyAnalysis(
        family_id=family_id,
        inventory_sha256=sealed.inventory_sha256,
        experiment_count=sealed.experiment_count,
        successful_experiment_ids=successful,
        failed_or_excluded_experiment_ids=unsuccessful,
        dataset_sha256=dataset_sha256,
        correction=correction,
        pbo=pbo,
        observation_start=dates[0],
        observation_end=dates[-1],
    )


def _algorithm_records(recorder: ResearchExperimentRecorder, family_id: str):
    with sqlite3.connect(recorder.algorithm_registry.database) as db:
        rows = db.execute(
            """SELECT e.experiment_id,e.dataset_sha256
               FROM algorithm_experiments e
               JOIN algorithm_candidates c ON c.candidate_id=e.candidate_id
               WHERE c.family=? ORDER BY e.experiment_id""",
            (family_id,),
        ).fetchall()
    return tuple({"experiment_id": row[0], "dataset_sha256": row[1]} for row in rows)

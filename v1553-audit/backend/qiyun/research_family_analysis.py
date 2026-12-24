"""Sealed-family statistical analysis for recorded research trials.

The caller supplies independently computed p-values and aligned daily returns.
This module never infers significance from headline backtest metrics.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import sqlite3
from typing import Mapping, Sequence

from .multiple_testing import PValueCorrectionResult, PBOResult, adjust_p_values, probability_of_backtest_overfitting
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
    recorder: ResearchExperimentRecorder, *, family_id: str,
    p_values: Mapping[str, float],
    candidate_returns: Mapping[str, Sequence[float]],
    observation_dates: Sequence[date],
    correction_method: str = "benjamini_hochberg",
    alpha: float = 0.05,
    partitions: int = 8,
) -> ResearchFamilyAnalysis:
    """Analyze exactly the successful trials in a sealed, parity-checked family.

    Statistical p-values and return series are external evidence. Their keys
    must exactly match all SUCCEEDED experiment IDs in the sealed inventory.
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
    if len(dates) < 8 or any(type(item) is not date for item in dates):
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
    successful = tuple(sorted(row["experiment_id"] for row in records if row["outcome"] == "SUCCEEDED"))
    unsuccessful = tuple(sorted(row["experiment_id"] for row in records if row["outcome"] != "SUCCEEDED"))
    if len(successful) < 4:
        raise ValueError("PBO分析至少需要4个成功登记的候选实验")
    if set(p_values) != set(successful):
        raise ValueError("p_values必须且只能覆盖实验族全部SUCCEEDED实验ID")
    if set(candidate_returns) != set(successful):
        raise ValueError("candidate_returns必须且只能覆盖实验族全部SUCCEEDED实验ID")

    with sqlite3.connect(recorder.algorithm_registry.database) as db:
        data_rows = db.execute(
            """SELECT e.experiment_id,e.dataset_sha256
               FROM algorithm_experiments e
               JOIN algorithm_candidates c ON c.candidate_id=e.candidate_id
               WHERE c.family=? ORDER BY e.experiment_id""",
            (family_id,),
        ).fetchall()
    dataset_hashes = {row[1] for row in data_rows}
    if len(dataset_hashes) != 1:
        raise ValueError("当前PBO分析要求同一实验族使用同一数据快照")
    dataset_sha256 = next(iter(dataset_hashes))

    matrix = []
    for experiment_id in successful:
        series = candidate_returns[experiment_id]
        if not isinstance(series, Sequence) or isinstance(series, (str, bytes)):
            raise ValueError("每个候选实验必须提供有序日收益序列")
        if len(series) != len(dates):
            raise ValueError("所有候选收益序列必须与观测日期一一对齐")
        matrix.append(tuple(series))

    correction = adjust_p_values(dict(p_values), method=correction_method, alpha=alpha)
    pbo = probability_of_backtest_overfitting(matrix, partitions=partitions)
    return ResearchFamilyAnalysis(
        family_id=family_id, inventory_sha256=sealed.inventory_sha256,
        experiment_count=sealed.experiment_count,
        successful_experiment_ids=successful,
        failed_or_excluded_experiment_ids=unsuccessful,
        dataset_sha256=dataset_sha256, correction=correction, pbo=pbo,
        observation_start=dates[0], observation_end=dates[-1],
    )


def analyze_recorded_research_family(
    recorder: ResearchExperimentRecorder, *, family_id: str,
    p_values: Mapping[str, float],
    correction_method: str = "benjamini_hochberg",
    alpha: float = 0.05,
    partitions: int = 8,
) -> ResearchFamilyAnalysis:
    """Load validation daily returns from durable experiment results and analyze a sealed family.

    P-values remain caller-supplied independent statistical evidence. Only
    validation returns are consumed; the final test period is never ranked or
    fed into PBO. All successful trials must expose the same validation dates.
    """
    if not isinstance(recorder, ResearchExperimentRecorder):
        raise TypeError("recorder类型无效")
    recorder.verify_family_inventory_parity(family_id)
    sealed = recorder.inventory_registry.get_sealed(family_id)
    with sqlite3.connect(recorder.inventory_registry.database) as db:
        inventory_rows = db.execute(
            "SELECT canonical_json FROM experiment_inventory WHERE family_id=? ORDER BY experiment_id",
            (family_id,),
        ).fetchall()
    inventory = [json.loads(row[0]) for row in inventory_rows]
    successful = {row["experiment_id"] for row in inventory if row["outcome"] == "SUCCEEDED"}
    with sqlite3.connect(recorder.algorithm_registry.database) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            """SELECT e.experiment_id,e.result_json,e.dataset_sha256
               FROM algorithm_experiments e
               JOIN algorithm_candidates c ON c.candidate_id=e.candidate_id
               WHERE c.family=? ORDER BY e.experiment_id""",
            (family_id,),
        ).fetchall()
    by_id = {row["experiment_id"]: row for row in rows}
    if set(by_id) != {row["experiment_id"] for row in inventory}:
        raise PermissionError("算法实验记录与封存实验清单不完全一致")
    returns = {}
    common_dates = None
    for experiment_id in sorted(successful):
        payload = json.loads(by_id[experiment_id]["result_json"])
        validation = payload.get("validation")
        if not isinstance(validation, dict):
            raise ValueError("成功实验缺少validation逐日结果:" + experiment_id)
        raw_dates = validation.get("observation_dates")
        raw_returns = validation.get("daily_returns")
        if not isinstance(raw_dates, list) or not isinstance(raw_returns, list):
            raise ValueError("成功实验缺少validation逐日日期/收益:" + experiment_id)
        dates = tuple(date.fromisoformat(item) for item in raw_dates)
        if common_dates is None:
            common_dates = dates
        elif dates != common_dates:
            raise ValueError("实验族所有validation逐日日期轴必须完全一致")
        returns[experiment_id] = tuple(raw_returns)
    if common_dates is None:
        raise ValueError("封存实验族没有成功实验")
    return analyze_sealed_research_family(
        recorder, family_id=family_id, p_values=p_values,
        candidate_returns=returns, observation_dates=common_dates,
        correction_method=correction_method, alpha=alpha, partitions=partitions,
    )

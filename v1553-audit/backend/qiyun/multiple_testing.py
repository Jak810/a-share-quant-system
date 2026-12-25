"""Combinatorially symmetric cross-validation (CSCV) PBO diagnostic.

Research diagnostic only. It is not a profitability guarantee or a substitute
for nested walk-forward evaluation. Inputs are aligned candidate return series.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import comb, fsum, isfinite
from numbers import Real
from typing import Sequence

_MAX_SPLITS = 4096
_MAX_WORK_UNITS = 10_000_000


@dataclass(frozen=True)
class PBOResult:
    probability_of_backtest_overfitting: float
    split_count: int
    candidate_count: int
    observation_count: int
    below_median_count: int
    median_oos_rank_fraction: float


def _sharpe(values: Sequence[float]) -> float:
    try:
        mean = fsum(values) / len(values)
    except OverflowError as exc:
        raise ValueError("CSCV收益均值统计溢出") from exc
    try:
        squared_deviations = fsum((value - mean) ** 2 for value in values)
    except OverflowError as exc:
        raise ValueError("CSCV收益数值范围导致方差溢出") from exc
    variance = squared_deviations / (len(values) - 1)
    if not isfinite(mean) or not isfinite(variance):
        raise ValueError("CSCV收益统计量必须为有限数值")
    if variance <= 0.0:
        raise ValueError("CSCV分区收益方差必须大于零")
    score = mean / variance ** 0.5
    if not isfinite(score):
        raise ValueError("CSCV Sharpe统计量必须为有限数值")
    return score


def _average_rank(values: Sequence[float], index: int) -> float:
    """Ascending rank (1=worst); average ranks preserve ties."""
    value = values[index]
    less = sum(item < value for item in values)
    equal = sum(item == value for item in values)
    return less + (equal + 1) / 2


def _winner_oos_rank_fraction(in_scores: Sequence[float], out_scores: Sequence[float]) -> float:
    """Average OOS rank across all exact-tied in-sample winners."""
    best = max(in_scores)
    winners = [index for index, score in enumerate(in_scores) if score == best]
    # CSCV relative rank uses N+1 normalization, keeping ranks strictly
    # inside (0, 1) and making the median threshold correspond to omega=0.5.
    denominator = len(out_scores) + 1
    return fsum(_average_rank(out_scores, index) / denominator
                for index in winners) / len(winners)


def probability_of_backtest_overfitting(
    candidate_returns: Sequence[Sequence[Real]], *, partitions: int = 8
) -> PBOResult:
    """Estimate PBO with CSCV using Sharpe as the selection/performance metric.

    Rows are candidate strategies; columns are chronologically ordered periods.
    The period count must divide evenly into an even number of partitions.
    Every half-partition combination is used as in-sample; its complement is
    out-of-sample. Exact in-sample ties average the OOS rank of all tied winners.
    """
    if isinstance(partitions, bool) or not isinstance(partitions, int):
        raise ValueError("partitions必须为偶数整数")
    if partitions < 4 or partitions % 2:
        raise ValueError("partitions必须为不小于4的偶数")
    if not isinstance(candidate_returns, Sequence) or isinstance(candidate_returns, (str, bytes)):
        raise ValueError("candidate_returns必须为二维数值序列")
    if len(candidate_returns) < 4:
        raise ValueError("CSCV至少需要4个候选策略")
    if any(not isinstance(row, Sequence) or isinstance(row, (str, bytes)) for row in candidate_returns):
        raise ValueError("每个候选策略必须提供一维收益序列")
    lengths = {len(row) for row in candidate_returns}
    if len(lengths) != 1:
        raise ValueError("所有候选策略的收益序列长度必须一致")
    observations = lengths.pop()
    if observations < 8 or observations % partitions:
        raise ValueError("观测数必须不少于8且可被partitions整除")

    split_count = comb(partitions, partitions // 2)
    if split_count > _MAX_SPLITS:
        raise ValueError("CSCV分区组合过多，超过安全计算上限")
    if len(candidate_returns) * observations * split_count > _MAX_WORK_UNITS:
        raise ValueError("CSCV计算规模超过安全工作量上限")

    rows: list[list[float]] = []
    for row in candidate_returns:
        converted: list[float] = []
        for value in row:
            if isinstance(value, bool) or not isinstance(value, Real):
                raise ValueError("收益必须为有限实数，且不得为布尔值")
            try:
                number = float(value)
            except (OverflowError, ValueError) as exc:
                raise ValueError("收益必须为有限实数，且不得为布尔值") from exc
            if not isfinite(number):
                raise ValueError("收益必须为有限实数，且不得为布尔值")
            converted.append(number)
        rows.append(converted)

    width = observations // partitions
    blocks = [(start, start + width) for start in range(0, observations, width)]
    half = partitions // 2
    below_median = 0
    rank_fractions: list[float] = []

    for in_sample_blocks in combinations(range(partitions), half):
        in_set = set(in_sample_blocks)
        out_sample_blocks = [i for i in range(partitions) if i not in in_set]

        def flatten(row: list[float], selected: Sequence[int]) -> list[float]:
            return [row[pos] for block in selected for pos in range(*blocks[block])]

        in_scores = [_sharpe(flatten(row, in_sample_blocks)) for row in rows]
        out_scores = [_sharpe(flatten(row, out_sample_blocks)) for row in rows]
        rank_fraction = _winner_oos_rank_fraction(in_scores, out_scores)
        rank_fractions.append(rank_fraction)
        if rank_fraction < 0.5:
            below_median += 1

    pbo = below_median / split_count
    ordered = sorted(rank_fractions)
    middle = len(ordered) // 2
    median_rank = (ordered[middle] if len(ordered) % 2 else
                   (ordered[middle - 1] + ordered[middle]) / 2)
    return PBOResult(
        probability_of_backtest_overfitting=pbo,
        split_count=split_count,
        candidate_count=len(rows),
        observation_count=observations,
        below_median_count=below_median,
        median_oos_rank_fraction=median_rank,
    )


@dataclass(frozen=True)
class AdjustedPValue:
    hypothesis: str
    raw_p_value: float
    adjusted_p_value: float
    significant: bool


@dataclass(frozen=True)
class PValueCorrectionResult:
    method: str
    alpha: float
    family_size: int
    hypotheses: tuple[AdjustedPValue, ...]


def adjust_p_values(
    p_values: dict[str, Real], *, method: str = "benjamini_hochberg",
    alpha: float = 0.05,
) -> PValueCorrectionResult:
    """Correct p-values across one explicitly supplied research family.

    Supports Bonferroni family-wise error control and Benjamini-Hochberg
    false-discovery-rate control. The caller must include every tested
    hypothesis; this function cannot detect omitted strategies or experiments.
    """
    if not isinstance(p_values, dict) or not p_values:
        raise ValueError("必须提供非空的完整假设族p值映射")
    if method not in {"bonferroni", "benjamini_hochberg"}:
        raise ValueError("method仅支持bonferroni或benjamini_hochberg")
    if isinstance(alpha, bool) or not isinstance(alpha, Real):
        raise ValueError("alpha必须为(0, 1)内的有限实数")
    alpha_value = float(alpha)
    if not isfinite(alpha_value) or not 0 < alpha_value < 1:
        raise ValueError("alpha必须为(0, 1)内的有限实数")

    normalized: list[tuple[str, float]] = []
    for name, raw in p_values.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("假设名称必须为非空字符串")
        if isinstance(raw, bool) or not isinstance(raw, Real):
            raise ValueError(f"{name}的p值必须为有限实数")
        value = float(raw)
        if not isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"{name}的p值必须位于[0, 1]")
        normalized.append((name, value))

    ordered = sorted(normalized, key=lambda item: (item[1], item[0]))
    family_size = len(ordered)
    adjusted: dict[str, float] = {}
    if method == "bonferroni":
        adjusted = {name: min(1.0, value * family_size)
                    for name, value in ordered}
    else:
        running = 1.0
        for rank in range(family_size, 0, -1):
            name, value = ordered[rank - 1]
            running = min(running, value * family_size / rank)
            adjusted[name] = min(1.0, running)

    rows = tuple(
        AdjustedPValue(name, value, adjusted[name], adjusted[name] <= alpha_value)
        for name, value in sorted(normalized,
                                  key=lambda item: (adjusted[item[0]], item[0]))
    )
    return PValueCorrectionResult(method, alpha_value, family_size, rows)


@dataclass(frozen=True)
class ResearchFamilyCandidate:
    candidate_id: str
    returns: tuple[float, ...]
    raw_p_value: float | None
    status: str = "completed"


@dataclass(frozen=True)
class ResearchFamilyManifest:
    """Immutable-by-value manifest of every attempted candidate in one family."""
    family_id: str
    candidates: tuple[ResearchFamilyCandidate, ...]
    partitions: int = 8

    def sha256(self) -> str:
        import hashlib
        import json
        # Validate before serialization so malformed evidence (especially NaN
        # p-values) fails with a domain-specific message, not JSON's encoder error.
        for item in self.candidates:
            if item.status == "completed":
                raw = item.raw_p_value
                if isinstance(raw, bool) or not isinstance(raw, Real):
                    raise ValueError(f"{item.candidate_id}的p值必须为有限实数")
                try:
                    value = float(raw)
                except (OverflowError, TypeError, ValueError) as exc:
                    raise ValueError(f"{item.candidate_id}的p值必须为有限实数") from exc
                if not isfinite(value) or not 0 <= value <= 1:
                    raise ValueError(f"{item.candidate_id}的p值必须位于[0, 1]")
            elif item.status in {"failed", "abandoned"}:
                if item.raw_p_value is not None or item.returns != ():
                    raise ValueError("失败或放弃的试验必须显式记录空收益和空p值")
            else:
                raise ValueError("实验状态仅支持completed、failed、abandoned")
        payload = {
            "family_id": self.family_id,
            "partitions": self.partitions,
            "candidates": [
                {"candidate_id": item.candidate_id,
                 "returns": list(item.returns),
                 "raw_p_value": item.raw_p_value,
                 "status": item.status}
                for item in self.candidates
            ],
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class FamilyRankedCandidate:
    candidate_id: str
    validation_net_return: float
    validation_max_drawdown: float
    raw_p_value: float
    adjusted_p_value: float
    significant: bool
    rank: int


@dataclass(frozen=True)
class ResearchFamilyRanking:
    family_id: str
    manifest_sha256: str
    pbo: PBOResult
    correction: PValueCorrectionResult
    candidates: tuple[FamilyRankedCandidate, ...]
    admitted_for_further_review: tuple[str, ...]


def rank_research_family(
    manifest: ResearchFamilyManifest,
    validation_metrics: dict[str, tuple[Real, Real]],
    *,
    expected_manifest_sha256: str,
    alpha: float = 0.05,
    correction_method: str = "benjamini_hochberg",
    max_pbo: float = 0.20,
) -> ResearchFamilyRanking:
    """Rank candidates only with complete-family statistical evidence.

    The manifest must enumerate every attempted trial. Completed trials carry
    aligned return series and raw p-values; failed/abandoned trials are retained
    in the correction family with p=1 and no fabricated return series. The
    caller pins the manifest digest in the experiment record. PBO is computed
    over completed candidates and is a family-wide gate; adjusted p-values and
    validation return/drawdown determine ordering. This is a research gate,
    not permission to trade.
    """
    if not isinstance(manifest, ResearchFamilyManifest):
        raise TypeError("manifest必须为ResearchFamilyManifest")
    if not isinstance(manifest.family_id, str) or not manifest.family_id.strip():
        raise ValueError("family_id必须为非空字符串")
    if not isinstance(manifest.candidates, tuple) or len(manifest.candidates) < 4:
        raise ValueError("实验家族必须以tuple列出至少4个候选/尝试")
    if any(not isinstance(item, ResearchFamilyCandidate) for item in manifest.candidates):
        raise ValueError("实验家族包含无效候选记录")
    ids = [item.candidate_id for item in manifest.candidates]
    if any(not isinstance(item, str) or not item.strip() for item in ids):
        raise ValueError("候选ID必须为非空字符串")
    if len(set(ids)) != len(ids):
        raise ValueError("实验家族存在重复候选ID")
    # Validate numeric evidence before canonical JSON hashing: NaN/Infinity are
    # not JSON values and must fail with a domain-specific p-value error.
    for item in manifest.candidates:
        if item.status == "completed":
            raw = item.raw_p_value
            if (isinstance(raw, bool) or not isinstance(raw, Real)
                    or not isfinite(float(raw)) or not 0 <= float(raw) <= 1):
                raise ValueError(f"{item.candidate_id}的原始p值必须位于[0, 1]且为有限实数")
        elif item.status in {"failed", "abandoned"}:
            if item.raw_p_value is not None or item.returns != ():
                raise ValueError("失败或放弃的试验必须显式记录空收益和空p值")
        else:
            raise ValueError("实验状态仅支持completed、failed、abandoned")
    digest = manifest.sha256()
    if (not isinstance(expected_manifest_sha256, str)
            or digest != expected_manifest_sha256):
        raise ValueError("实验家族清单摘要不匹配，拒绝排名")
    completed = [item for item in manifest.candidates if item.status == "completed"]
    failed = [item for item in manifest.candidates if item.status in {"failed", "abandoned"}]
    if len(completed) < 4:
        raise ValueError("完整实验家族至少需要4个成功完成且有收益序列的候选")
    if len(completed) + len(failed) != len(manifest.candidates):
        raise ValueError("实验状态仅支持completed、failed、abandoned")
    for item in manifest.candidates:
        if item.status == "completed":
            if not isinstance(item.returns, tuple) or not item.returns:
                raise ValueError("已完成候选必须提供收益序列")
            if item.raw_p_value is None:
                raise ValueError("已完成候选必须提供原始p值")
        else:
            if item.returns != () or item.raw_p_value is not None:
                raise ValueError("失败或放弃的试验必须显式记录空收益和空p值")
    completed_ids = {item.candidate_id for item in completed}
    if not isinstance(validation_metrics, dict) or set(validation_metrics) != completed_ids:
        raise ValueError("验证指标必须与完整家族中已完成候选ID完全一致")
    if isinstance(max_pbo, bool) or not isinstance(max_pbo, Real):
        raise ValueError("max_pbo必须为[0, 1]内有限数值")
    pbo_limit = float(max_pbo)
    if not isfinite(pbo_limit) or not 0 <= pbo_limit <= 1:
        raise ValueError("max_pbo必须为[0, 1]内有限数值")

    normalized_metrics: dict[str, tuple[float, float]] = {}
    for candidate_id, pair in validation_metrics.items():
        if not isinstance(pair, tuple) or len(pair) != 2:
            raise ValueError("验证指标必须为(净收益, 最大回撤)二元组")
        net_return, drawdown = pair
        if (isinstance(net_return, bool) or not isinstance(net_return, Real)
                or isinstance(drawdown, bool) or not isinstance(drawdown, Real)):
            raise ValueError("验证收益和回撤必须为有限实数")
        net_value, drawdown_value = float(net_return), float(drawdown)
        if (not isfinite(net_value) or not isfinite(drawdown_value)
                or drawdown_value < 0):
            raise ValueError("验证收益和回撤必须为有限数值且回撤不得为负")
        normalized_metrics[candidate_id] = (net_value, drawdown_value)

    # Failed/abandoned trials remain in the correction family with p=1.0;
    # they are not silently omitted from the multiple-testing denominator.
    p_values = {
        item.candidate_id: (item.raw_p_value if item.status == "completed" else 1.0)
        for item in manifest.candidates
    }
    correction = adjust_p_values(p_values, method=correction_method, alpha=alpha)
    corrected = {item.hypothesis: item for item in correction.hypotheses}
    pbo = probability_of_backtest_overfitting(
        [item.returns for item in completed],
        partitions=manifest.partitions,
    )
    # Only completed trials have validation metrics and can be ranked.
    # Failed/abandoned trials remain in correction.family_size with p=1.0.
    ranked_ids = sorted(
        (item.candidate_id for item in completed),
        key=lambda candidate_id: (
            not corrected[candidate_id].significant,
            -normalized_metrics[candidate_id][0],
            normalized_metrics[candidate_id][1],
            candidate_id,
        ),
    )
    rows = tuple(
        FamilyRankedCandidate(
            candidate_id,
            normalized_metrics[candidate_id][0],
            normalized_metrics[candidate_id][1],
            corrected[candidate_id].raw_p_value,
            corrected[candidate_id].adjusted_p_value,
            corrected[candidate_id].significant,
            rank,
        )
        for rank, candidate_id in enumerate(ranked_ids, 1)
    )
    eligible = tuple(
        row.candidate_id for row in rows
        if row.significant and pbo.probability_of_backtest_overfitting <= pbo_limit
    )
    return ResearchFamilyRanking(
        manifest.family_id, digest, pbo, correction, rows, eligible,
    )

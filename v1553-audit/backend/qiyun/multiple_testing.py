"""Combinatorially symmetric cross-validation (CSCV) PBO diagnostic.

This is a research diagnostic, not a profitability guarantee or a substitute for
nested walk-forward evaluation. Inputs must be aligned candidate return series
with finite, non-boolean numeric observations.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import comb, fsum, log
from numbers import Real
from typing import Sequence


@dataclass(frozen=True)
class PBOResult:
    probability_of_backtest_overfitting: float
    split_count: int
    candidate_count: int
    observation_count: int
    below_median_count: int
    median_oos_rank_fraction: float


def _sharpe(values: Sequence[float]) -> float:
    mean = fsum(values) / len(values)
    variance = fsum((value - mean) ** 2 for value in values) / (len(values) - 1)
    if variance <= 0.0:
        raise ValueError("CSCV分区收益方差必须大于零")
    return mean / variance ** 0.5


def _average_rank(values: Sequence[float], index: int) -> float:
    """Ascending rank (1=worst); average ranks preserve ties."""
    value = values[index]
    less = sum(item < value for item in values)
    equal = sum(item == value for item in values)
    return less + (equal + 1) / 2


def probability_of_backtest_overfitting(
    candidate_returns: Sequence[Sequence[Real]], *, partitions: int = 8
) -> PBOResult:
    """Estimate PBO with CSCV using Sharpe as the selection/performance metric.

    Rows are candidate strategies; columns are chronologically ordered periods.
    The period count must divide evenly into an even number of partitions.
    Every half-partition combination is used as in-sample; its complement is
    out-of-sample. Tied in-sample winners use the first candidate deterministically.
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
    rows: list[list[float]] = []
    for row in candidate_returns:
        converted: list[float] = []
        for value in row:
            if isinstance(value, bool) or not isinstance(value, Real):
                raise ValueError("收益必须为有限实数，且不得为布尔值")
            number = float(value)
            if not __import__("math").isfinite(number):
                raise ValueError("收益必须为有限实数，且不得为布尔值")
            converted.append(number)
        rows.append(converted)

    width = observations // partitions
    blocks = [
        (start, start + width)
        for start in range(0, observations, width)
    ]
    half = partitions // 2
    below_median = 0
    rank_fractions: list[float] = []
    split_count = 0

    for in_sample_blocks in combinations(range(partitions), half):
        in_set = set(in_sample_blocks)
        out_sample_blocks = [i for i in range(partitions) if i not in in_set]

        def flatten(row: list[float], selected: Sequence[int]) -> list[float]:
            return [row[pos] for block in selected for pos in range(*blocks[block])]

        in_scores = [_sharpe(flatten(row, in_sample_blocks)) for row in rows]
        winner = max(range(len(rows)), key=lambda idx: in_scores[idx])
        out_scores = [_sharpe(flatten(row, out_sample_blocks)) for row in rows]
        rank = _average_rank(out_scores, winner)
        fraction = rank / len(rows)
        rank_fractions.append(fraction)
        if fraction <= 0.5:
            below_median += 1
        split_count += 1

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

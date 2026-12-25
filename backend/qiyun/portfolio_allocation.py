"""Deterministic cross-sectional portfolio weight allocation.

This module converts a ranked research universe into target weights only.
It does not generate orders, model fills, or authorize trading.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Sequence


@dataclass(frozen=True)
class AllocationCandidate:
    code: str
    industry: str
    score: float


@dataclass(frozen=True)
class TargetWeight:
    code: str
    industry: str
    score: float
    weight: float


def allocate_ranked_weights(
    candidates: Sequence[AllocationCandidate],
    *,
    max_positions: int = 20,
    target_exposure: float = 0.95,
    max_single_weight: float = 0.10,
    max_industry_weight: float = 0.25,
) -> tuple[TargetWeight, ...]:
    """Allocate exposure proportionally to positive scores under name/industry caps.

    Candidates are selected by descending score, then code. Residual exposure
    is redistributed among uncapped candidates; if aggregate caps prevent full
    deployment, the unallocated remainder stays as cash.
    """
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)):
        raise TypeError("candidates必须为候选序列")
    if isinstance(max_positions, bool) or not isinstance(max_positions, int) or max_positions <= 0:
        raise ValueError("max_positions必须为正整数")
    limits = (target_exposure, max_single_weight, max_industry_weight)
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not isfinite(x) for x in limits):
        raise ValueError("权重参数必须为有限数值")
    if not 0 < target_exposure <= 1 or not 0 < max_single_weight <= 1 or not 0 < max_industry_weight <= 1:
        raise ValueError("目标敞口和单票/行业上限必须位于(0,1]")
    if max_single_weight > max_industry_weight:
        # Allowed: the industry cap can still bind a single-name industry.
        pass

    seen: set[str] = set()
    valid: list[AllocationCandidate] = []
    for item in candidates:
        if not isinstance(item, AllocationCandidate):
            raise TypeError("候选项必须为AllocationCandidate")
        if (not item.code or item.code != item.code.strip()
                or not item.industry or item.industry != item.industry.strip()):
            raise ValueError("证券代码和行业不能为空且必须规范")
        if item.code in seen:
            raise ValueError("候选证券代码重复")
        seen.add(item.code)
        if isinstance(item.score, bool) or not isinstance(item.score, (int, float)) or not isfinite(item.score):
            raise ValueError("候选评分必须为有限数值")
        if item.score > 0:
            valid.append(item)

    selected = sorted(valid, key=lambda x: (-x.score, x.code))[:max_positions]
    if not selected:
        return ()

    weights = {item.code: 0.0 for item in selected}
    industry_weights: dict[str, float] = {}
    remaining = target_exposure
    # Water-filling redistributes weight after a name or industry reaches a cap.
    for _ in range(len(selected) + len({x.industry for x in selected}) + 1):
        active = [
            item for item in selected
            if max_single_weight - weights[item.code] > 1e-12
            and max_industry_weight - industry_weights.get(item.industry, 0.0) > 1e-12
        ]
        if remaining <= 1e-12 or not active:
            break
        score_total = sum(item.score for item in active)
        if score_total <= 0:
            break
        proposals = [(item, remaining * item.score / score_total) for item in active]
        allocated = 0.0
        for item, proposed in proposals:
            name_room = max(0.0, max_single_weight - weights[item.code])
            industry_room = max(0.0, max_industry_weight - industry_weights.get(item.industry, 0.0))
            amount = min(proposed, name_room, industry_room)
            if amount > 0:
                weights[item.code] += amount
                industry_weights[item.industry] = industry_weights.get(item.industry, 0.0) + amount
                allocated += amount
        if allocated <= 1e-12:
            break
        remaining = max(0.0, remaining - allocated)

    return tuple(
        TargetWeight(item.code, item.industry, float(item.score), round(weights[item.code], 12))
        for item in selected if weights[item.code] > 1e-12
    )

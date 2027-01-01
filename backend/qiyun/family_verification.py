"""Independent verification of the eight strategy families.

Each family is invoked through its own generator. A blocked family must raise
rather than emit SMA or trend orders. This module does not grant trading rights.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

from .algorithm_library import EIGHT_FAMILIES, capability_map
from .backtest import HistoricalBar
from .signals import sma_crossover_orders
from .strategy_families import generate_family_orders


FAMILY_VERIFY_STATUS = {
    "multi_factor": "genuine",
    "statistical_arbitrage": "approximation",
    "machine_learning": "genuine",
    "trend_momentum": "genuine",
    "volatility": "genuine",
    "portfolio_optimization": "genuine",
    "market_microstructure": "blocked_on_data",
    "adaptive_reinforcement": "genuine",
}


@dataclass(frozen=True)
class FamilyVerification:
    family: str
    status: str
    order_count: int
    error: str | None
    silent_sma_fallback: bool
    notes: str


def _order_keys(orders) -> tuple[tuple, ...]:
    return tuple(
        (item.code, item.signal_at, item.side.value, item.quantity, item.source)
        for item in orders
    )


def verify_family(
    family: str,
    bars: Sequence[HistoricalBar],
    parameters: Mapping | None = None,
) -> FamilyVerification:
    if family not in EIGHT_FAMILIES:
        raise ValueError(f"未知策略族:{family}")
    status = FAMILY_VERIFY_STATUS[family]
    sma = sma_crossover_orders(tuple(bars), fast_window=5, slow_window=20, quantity=100)
    try:
        orders = generate_family_orders(family, bars, parameters)
    except ValueError as exc:
        return FamilyVerification(family, status, 0, str(exc), False, "blocked family failed closed")
    silent = bool(orders) and _order_keys(orders) == _order_keys(sma) and family not in {
        "trend_momentum",
    }
    # trend_momentum may include an SMA member; equality with pure SMA is still a fallback.
    if family == "trend_momentum" and _order_keys(orders) == _order_keys(sma):
        silent = True
    notes = next(item.notes for key, item in capability_map().items() if key[0] == family)
    return FamilyVerification(family, status, len(orders), None, silent, notes)


def verify_eight_families(
    bars_by_family: Mapping[str, Sequence[HistoricalBar]],
) -> tuple[FamilyVerification, ...]:
    missing = [family for family in EIGHT_FAMILIES if family not in bars_by_family]
    if missing:
        raise ValueError("缺少策略族验证行情:" + ",".join(missing))
    reports = tuple(verify_family(family, bars_by_family[family]) for family in EIGHT_FAMILIES)
    if any(item.silent_sma_fallback for item in reports):
        raise AssertionError("策略族出现静默SMA回退")
    micro = next(item for item in reports if item.family == "market_microstructure")
    if micro.error is None:
        raise AssertionError("微观结构族在缺少盘口合同时必须失败")
    return reports

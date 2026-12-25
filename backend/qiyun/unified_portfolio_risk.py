"""Unified bottom-up portfolio risk gate for paper/research workflows.

This module combines ETF look-through, sector/theme concentration, correlation
clusters and liquidity capacity. It does not issue trading authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from itertools import combinations
from typing import Mapping, Sequence

from .risk_exposure import ExposureSnapshot, Holding, ETFComponentSnapshot, Component, build_exposure_snapshot


def _d(value: object, name: str, *, positive: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name}必须是有限数值")
    try:
        out = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{name}必须是有限数值") from None
    if not out.is_finite() or out < 0 or (positive and out == 0):
        raise ValueError(f"{name}必须是有限{'正' if positive else '非负'}数值")
    return out


@dataclass(frozen=True)
class LiquidityObservation:
    code: str
    average_daily_value: Decimal
    as_of: date
    source: str
    observations: int

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("流动性证券代码无效")
        object.__setattr__(self, "code", self.code.strip())
        object.__setattr__(self, "average_daily_value", _d(self.average_daily_value, "日均成交额", positive=True))
        if not isinstance(self.as_of, date) or isinstance(self.as_of, datetime):
            raise ValueError("流动性基准日期无效")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("流动性数据来源不能为空")
        if isinstance(self.observations, bool) or not isinstance(self.observations, int) or self.observations < 1:
            raise ValueError("流动性样本数无效")


@dataclass(frozen=True)
class CorrelationObservation:
    left: str
    right: str
    correlation: Decimal
    observations: int
    as_of: date

    def __post_init__(self) -> None:
        if (not isinstance(self.left, str) or not self.left.strip()
                or not isinstance(self.right, str) or not self.right.strip()
                or self.left.strip() == self.right.strip()):
            raise ValueError("相关性证券对无效")
        object.__setattr__(self, "left", self.left.strip())
        object.__setattr__(self, "right", self.right.strip())
        # Preserve sign while enforcing finite [-1, 1].
        try:
            raw = Decimal(str(self.correlation))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("相关系数必须是有限数值") from None
        if not raw.is_finite() or raw < -1 or raw > 1:
            raise ValueError("相关系数必须在[-1,1]")
        object.__setattr__(self, "correlation", raw)
        if isinstance(self.observations, bool) or not isinstance(self.observations, int) or self.observations < 20:
            raise ValueError("相关性样本数不得少于20")
        if not isinstance(self.as_of, date) or isinstance(self.as_of, datetime):
            raise ValueError("相关性基准日期无效")


@dataclass(frozen=True)
class UnifiedPortfolioRiskLimits:
    max_sector_weight: Decimal = Decimal("0.30")
    max_theme_weight: Decimal = Decimal("0.35")
    high_correlation_threshold: Decimal = Decimal("0.80")
    max_correlation_cluster_weight: Decimal = Decimal("0.50")
    max_liquidation_days: Decimal = Decimal("5")
    max_participation_rate: Decimal = Decimal("0.10")
    min_correlation_observations: int = 20
    min_liquidity_observations: int = 20
    max_data_age_days: int = 3

    def __post_init__(self) -> None:
        for name in ("max_sector_weight", "max_theme_weight", "high_correlation_threshold",
                     "max_correlation_cluster_weight", "max_participation_rate"):
            value = _d(getattr(self, name), name, positive=True)
            if value > 1:
                raise ValueError(f"{name}不得超过1")
            object.__setattr__(self, name, value)
        days = _d(self.max_liquidation_days, "max_liquidation_days", positive=True)
        object.__setattr__(self, "max_liquidation_days", days)
        for name in ("min_correlation_observations", "min_liquidity_observations", "max_data_age_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name}无效")


@dataclass(frozen=True)
class UnifiedPortfolioRiskReport:
    valid: bool
    exposure: ExposureSnapshot
    sector_breaches: tuple[str, ...]
    theme_breaches: tuple[str, ...]
    correlation_clusters: tuple[tuple[str, ...], ...]
    correlation_cluster_breaches: tuple[str, ...]
    liquidation_days: tuple[tuple[str, Decimal], ...]
    liquidity_breaches: tuple[str, ...]
    blockers: tuple[str, ...]
    evidence_digest: str


def assess_unified_portfolio_risk(
    holdings: Sequence[Holding],
    etf_components: Mapping[str, ETFComponentSnapshot],
    *,
    security_metadata: Mapping[str, Component],
    liquidity: Mapping[str, LiquidityObservation],
    correlations: Sequence[CorrelationObservation],
    as_of: date,
    limits: UnifiedPortfolioRiskLimits = UnifiedPortfolioRiskLimits(),
) -> UnifiedPortfolioRiskReport:
    """Fail closed on incomplete classification, correlation matrix or liquidity evidence."""
    if not isinstance(as_of, date) or isinstance(as_of, datetime):
        raise ValueError("评估日期无效")
    if not isinstance(limits, UnifiedPortfolioRiskLimits):
        raise ValueError("风险限额类型无效")
    if not isinstance(liquidity, Mapping):
        raise ValueError("流动性证据必须为映射")
    if not isinstance(correlations, (tuple, list)):
        raise ValueError("相关性证据必须为序列")
    exposure = build_exposure_snapshot(holdings, etf_components,
                                       security_metadata=security_metadata, as_of=as_of)
    blockers = list(exposure.blockers)
    if exposure.valid and exposure.concentration is not None:
        if not exposure.concentration.complete:
            blockers.append("行业或主题分类不完整，禁止通过统一组合风险闸门")
    sector_breaches: list[str] = []
    theme_breaches: list[str] = []
    if exposure.valid and exposure.concentration is not None:
        for row in exposure.concentration.by_sector:
            if row.weight > limits.max_sector_weight:
                sector_breaches.append(f"行业{row.key}权重{row.weight}超过上限{limits.max_sector_weight}")
        for row in exposure.concentration.by_theme:
            if row.weight > limits.max_theme_weight:
                theme_breaches.append(f"主题{row.key}权重{row.weight}超过上限{limits.max_theme_weight}")
    blockers.extend(sector_breaches)
    blockers.extend(theme_breaches)

    underlying = {row.key: row.market_value for row in (exposure.market_value.rows if exposure.valid and exposure.market_value else ())}
    symbols = sorted(underlying)
    expected_pairs = {tuple(sorted(pair)) for pair in combinations(symbols, 2)}
    pair_map: dict[tuple[str, str], CorrelationObservation] = {}
    for item in correlations:
        if not isinstance(item, CorrelationObservation):
            blockers.append("相关性证据对象类型无效")
            continue
        key = tuple(sorted((item.left, item.right)))
        if key not in expected_pairs:
            blockers.append(f"相关性证券对不属于当前底层组合：{key}")
            continue
        if key in pair_map:
            blockers.append(f"相关性证券对重复：{key}")
            continue
        age = (as_of - item.as_of).days
        if age < 0 or age > limits.max_data_age_days or item.observations < limits.min_correlation_observations:
            blockers.append(f"相关性数据过期或样本不足：{key}")
            continue
        pair_map[key] = item
    missing_pairs = sorted(expected_pairs - set(pair_map))
    if missing_pairs:
        blockers.append(f"相关性矩阵不完整，缺少{len(missing_pairs)}组底层证券相关性")

    # Connected components of high-positive-correlation edges; aggregate underlying values.
    parent = {symbol: symbol for symbol in symbols}
    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    for key, item in pair_map.items():
        if item.correlation >= limits.high_correlation_threshold:
            union(*key)
    grouped: dict[str, list[str]] = {}
    for symbol in symbols:
        grouped.setdefault(find(symbol), []).append(symbol)
    clusters = tuple(sorted((tuple(sorted(v)) for v in grouped.values() if len(v) > 1)))
    total = exposure.market_value.total_market_value if exposure.valid and exposure.market_value else Decimal("0")
    cluster_breaches: list[str] = []
    for cluster in clusters:
        weight = sum((underlying[x] for x in cluster), Decimal("0")) / total
        if weight > limits.max_correlation_cluster_weight:
            cluster_breaches.append(f"高相关簇{','.join(cluster)}权重{weight}超过上限{limits.max_correlation_cluster_weight}")
    blockers.extend(cluster_breaches)

    liquidity_days: list[tuple[str, Decimal]] = []
    liquidity_breaches: list[str] = []
    for code, value in sorted(underlying.items()):
        obs = liquidity.get(code) if isinstance(liquidity, Mapping) else None
        if not isinstance(obs, LiquidityObservation) or obs.code != code:
            blockers.append(f"底层证券{code}缺少有效流动性证据")
            continue
        age = (as_of - obs.as_of).days
        if age < 0 or age > limits.max_data_age_days or obs.observations < limits.min_liquidity_observations:
            blockers.append(f"底层证券{code}流动性数据过期或样本不足")
            continue
        days = value / (obs.average_daily_value * limits.max_participation_rate)
        liquidity_days.append((code, days))
        if days > limits.max_liquidation_days:
            liquidity_breaches.append(f"底层证券{code}按参与率{limits.max_participation_rate}预计需{days}日退出，超过{limits.max_liquidation_days}日")
    blockers.extend(liquidity_breaches)

    payload = {
        "as_of": as_of.isoformat(),
        "exposure_digest": exposure.market_value.source_digest if exposure.market_value else None,
        "limits": {k: str(v) for k, v in vars(limits).items()},
        "correlations": [(k, str(v.correlation), v.observations, v.as_of.isoformat()) for k, v in sorted(pair_map.items())],
        "liquidity": [(k, str(v.average_daily_value), v.as_of.isoformat(), v.observations, v.source)
                      for k, v in sorted(liquidity.items()) if isinstance(v, LiquidityObservation)],
        "blockers": blockers,
    }
    digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    return UnifiedPortfolioRiskReport(not blockers, exposure, tuple(sector_breaches), tuple(theme_breaches),
                                      clusters, tuple(cluster_breaches), tuple(liquidity_days),
                                      tuple(liquidity_breaches), tuple(blockers), digest)

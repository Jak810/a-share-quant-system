"""账户组合级风险诊断；只做风险评估，不签发交易授权或订单。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from numbers import Real
from typing import Mapping, Sequence

from .models import Account, RiskConfig
from .risk_policy import RiskPolicySnapshot
from .portfolio import CorrelationPair


def _finite(value) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


@dataclass(frozen=True)
class PositionExposure:
    code: str
    market_value: float
    asset_weight: float


@dataclass(frozen=True)
class SectorExposure:
    sector: str
    market_value: float
    asset_weight: float
    symbols: tuple[str, ...]


@dataclass(frozen=True)
class PortfolioRiskReport:
    valid: bool
    allowed_for_research: bool
    total_exposure: float | None
    cash_weight: float | None
    position_exposures: tuple[PositionExposure, ...]
    sector_exposures: tuple[SectorExposure, ...]
    concentration_hhi: float | None
    high_correlation_pairs: tuple[CorrelationPair, ...]
    unknown_sector_symbols: tuple[str, ...]
    warnings: tuple[str, ...]
    blockers: tuple[str, ...]


def assess_portfolio_risk(
    account: Account,
    sector_by_code: Mapping[str, str],
    correlations: Sequence[CorrelationPair] = (),
    config: RiskConfig | None = None,
    policy: RiskPolicySnapshot | None = None,
    max_sector_exposure: float = 0.30,
    high_correlation_threshold: float = 0.80,
) -> PortfolioRiskReport:
    """按账户总资产计算持仓、行业和相关性风险；未知行业不会被归入虚构行业。"""
    if config is not None and policy is not None:
        raise ValueError("不得同时传入独立config和中央risk policy")
    if policy is not None and not isinstance(policy, RiskPolicySnapshot):
        raise ValueError("中央风险政策快照类型无效")
    cfg = policy.config if policy is not None else (RiskConfig() if config is None else config)
    if not isinstance(cfg, RiskConfig):
        raise ValueError("风控配置类型无效")
    if not _finite(max_sector_exposure) or not 0 < max_sector_exposure <= 1:
        raise ValueError("行业敞口上限必须在(0, 1]范围内")
    if not _finite(high_correlation_threshold) or not -1 <= high_correlation_threshold <= 1:
        raise ValueError("相关性阈值必须在[-1, 1]范围内")
    max_sector_exposure = float(max_sector_exposure)
    high_correlation_threshold = float(high_correlation_threshold)
    if not isinstance(account, Account):
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (),
                                   ("账户类型无效",))
    if not isinstance(sector_by_code, Mapping):
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (),
                                   ("行业映射类型无效",))
    if not isinstance(correlations, Sequence) or isinstance(correlations, (str, bytes)):
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (),
                                   ("相关性列表类型无效",))

    blockers: list[str] = []
    warnings: list[str] = []
    if account.total_asset is None or not _finite(account.total_asset) or account.total_asset <= 0:
        blockers.append("总资产未知或非正数")
    if account.cash is None or not _finite(account.cash) or account.cash < 0:
        blockers.append("现金未知或为负数")
    if blockers:
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (), tuple(blockers))

    assert account.total_asset is not None and account.cash is not None
    total = float(account.total_asset)
    if account.cash > total:
        blockers.append("现金大于总资产，账户数据口径冲突")

    seen: set[str] = set()
    values: dict[str, float] = {}
    for p in account.positions:
        if not p.code or p.code in seen:
            blockers.append(f"持仓证券代码为空或重复：{p.code!r}")
            continue
        seen.add(p.code)
        if (not _finite(p.shares) or not _finite(p.cost) or p.shares <= 0
                or p.cost <= 0 or p.market_price is None
                or not _finite(p.market_price) or p.market_price <= 0):
            blockers.append(f"持仓 {p.code} 股数或现价缺失/异常")
            continue
        values[p.code] = float(p.shares) * float(p.market_price)
        if not _finite(values[p.code]):
            blockers.append(f"持仓 {p.code} 市值计算结果无效")
            del values[p.code]

    valid_correlations: list[CorrelationPair] = []
    for pair in correlations:
        if (not isinstance(pair, CorrelationPair)
                or not isinstance(pair.left, str) or not pair.left.strip()
                or not isinstance(pair.right, str) or not pair.right.strip()
                or pair.left == pair.right or not _finite(pair.correlation)
                or not -1 <= float(pair.correlation) <= 1):
            blockers.append("相关性数据无效")
            continue
        valid_correlations.append(pair)

    market_value = sum(values.values())
    asset_value = account.cash + market_value
    if (not _finite(market_value) or not _finite(asset_value)
            or not _finite(total * 0.05)):
        blockers.append("组合市值或资产口径计算结果无效")
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (),
                                   tuple(blockers))
    if asset_value - total > total * 0.05:
        blockers.append("现金与持仓市值之和明显超过总资产，疑似口径冲突")
    exposure = market_value / total
    cash_weight = account.cash / total
    if not _finite(exposure) or not _finite(cash_weight):
        blockers.append("组合敞口或现金权重计算结果无效")
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (),
                                   tuple(blockers))
    if exposure > cfg.max_total_exposure + 1e-12:
        blockers.append(f"组合总敞口 {exposure:.1%} 超过上限 {cfg.max_total_exposure:.1%}")

    position_rows = tuple(
        PositionExposure(code, round(value, 2), round(value / total, 6))
        for code, value in sorted(values.items(), key=lambda item: item[1], reverse=True)
    )
    try:
        hhi = sum((value / total) ** 2 for value in values.values()) if values else 0.0
    except OverflowError:
        hhi = float("inf")
    if not _finite(hhi):
        blockers.append("持仓集中度计算结果无效")
        return PortfolioRiskReport(False, False, None, None, (), (), None, (), (), (),
                                   tuple(blockers))

    sector_values: dict[str, float] = {}
    sector_symbols: dict[str, list[str]] = {}
    unknown: list[str] = []
    for code, value in values.items():
        sector = sector_by_code.get(code)
        if not isinstance(sector, str) or not sector.strip():
            unknown.append(code)
            continue
        sector = sector.strip()
        sector_values[sector] = sector_values.get(sector, 0.0) + value
        sector_symbols.setdefault(sector, []).append(code)

    sector_rows = tuple(
        SectorExposure(name, round(value, 2), round(value / total, 6), tuple(sorted(sector_symbols[name])))
        for name, value in sorted(sector_values.items(), key=lambda item: item[1], reverse=True)
    )
    for row in sector_rows:
        if row.asset_weight > max_sector_exposure:
            warnings.append(f"行业 {row.sector} 敞口 {row.asset_weight:.1%} 超过诊断阈值 {max_sector_exposure:.1%}")
    if unknown:
        warnings.append("部分持仓缺少可信行业分类，行业集中度统计不完整")

    high_pairs = tuple(sorted(
        (pair for pair in valid_correlations if pair.correlation >= high_correlation_threshold
         and pair.left in values and pair.right in values),
        key=lambda pair: pair.correlation, reverse=True,
    ))
    for pair in high_pairs:
        if pair.left in values and pair.right in values:
            warnings.append(f"持仓 {pair.left}/{pair.right} 高正相关({pair.correlation:.2f})，分散化效果有限")

    if hhi >= 0.20:
        warnings.append("个股市值集中度较高（HHI≥0.20）")
    if blockers:
        warnings.extend([])
    valid = not blockers
    return PortfolioRiskReport(
        valid=valid,
        allowed_for_research=valid,
        total_exposure=round(exposure, 6),
        cash_weight=round(cash_weight, 6),
        position_exposures=position_rows,
        sector_exposures=sector_rows,
        concentration_hhi=round(hhi, 6),
        high_correlation_pairs=high_pairs,
        unknown_sector_symbols=tuple(sorted(unknown)),
        warnings=tuple(warnings),
        blockers=tuple(blockers),
    )

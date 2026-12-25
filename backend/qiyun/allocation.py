"""确定性组合资金分配建议；不签发授权、不创建或提交订单。"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from numbers import Real
from typing import Mapping, Sequence

from .models import Account, MAX_ORDER_SHARES, RiskConfig
from .risk_policy import RiskPolicySnapshot
from .portfolio import CorrelationPair


def _finite_number(value: object) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


@dataclass(frozen=True)
class AllocationCandidate:
    code: str
    score: float
    entry_price: float
    stop_price: float
    sector: str | None


@dataclass(frozen=True)
class AllocationLine:
    code: str
    shares: int
    entry_price: float
    estimated_value: float
    estimated_risk: float
    asset_weight_after: float
    sector_weight_after: float | None
    score: float
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class AllocationPlan:
    valid: bool
    total_asset: float | None
    cash_available: float | None
    planned_value: float
    projected_total_exposure: float | None
    lines: tuple[AllocationLine, ...]
    rejected: tuple[str, ...]
    warnings: tuple[str, ...]
    research_only: bool = True


def allocate_capital(
    account: Account,
    candidates: Sequence[AllocationCandidate],
    *,
    sector_by_code: Mapping[str, str] | None = None,
    correlations: Sequence[CorrelationPair] = (),
    config: RiskConfig | None = None,
    policy: RiskPolicySnapshot | None = None,
    max_sector_exposure: float | None = None,
    high_correlation_threshold: float = 0.80,
    estimated_fee_rate: float = 0.0003,
    slippage_rate: float = 0.001,
) -> AllocationPlan:
    """按评分从高到低分配，逐项执行现金、总敞口、单股和单笔止损风险约束。

    已持仓证券不重复建立第二个买点仓位；未知行业在启用行业上限时拒绝分配。
    相关性高于阈值时折减该候选的单笔风险预算，不把相关性当成收益预测。
    """
    if config is not None and policy is not None:
        raise ValueError("不得同时传入独立config和中央risk policy")
    if policy is not None and not isinstance(policy, RiskPolicySnapshot):
        raise ValueError("中央风险政策快照类型无效")
    cfg = policy.config if policy is not None else (RiskConfig() if config is None else config)
    if not isinstance(cfg, RiskConfig):
        raise ValueError("风控配置类型无效")
    if max_sector_exposure is not None and (
        not _finite_number(max_sector_exposure) or not 0 < float(max_sector_exposure) <= 1
    ):
        raise ValueError("行业敞口上限必须在(0, 1]范围内")
    if not _finite_number(high_correlation_threshold) or not 0 <= float(high_correlation_threshold) <= 1:
        raise ValueError("相关性阈值必须在[0, 1]范围内")
    for name, value in (("estimated_fee_rate", estimated_fee_rate), ("slippage_rate", slippage_rate)):
        if not _finite_number(value) or not 0 <= float(value) <= 0.1:
            raise ValueError(f"{name}必须为[0, 0.1]范围内的有限比例")
    estimated_fee_rate = float(estimated_fee_rate)
    slippage_rate = float(slippage_rate)
    if max_sector_exposure is not None:
        max_sector_exposure = float(max_sector_exposure)
    high_correlation_threshold = float(high_correlation_threshold)
    if not isinstance(account, Account):
        return AllocationPlan(False, None, None, 0.0, None, (), (), ("账户类型无效",))
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)):
        return AllocationPlan(False, None, None, 0.0, None, (), (), ("候选列表类型无效",))
    if sector_by_code is not None and not isinstance(sector_by_code, Mapping):
        return AllocationPlan(False, None, None, 0.0, None, (), (), ("行业映射类型无效",))
    if not isinstance(correlations, Sequence) or isinstance(correlations, (str, bytes)):
        return AllocationPlan(False, None, None, 0.0, None, (), (), ("相关性列表类型无效",))
    if account.total_asset is None or not isfinite(float(account.total_asset)) or account.total_asset <= 0:
        return AllocationPlan(False, None, None, 0.0, None, (), (), ("总资产未知或无效",))
    if account.cash is None or not isfinite(float(account.cash)) or account.cash < 0:
        return AllocationPlan(False, float(account.total_asset), None, 0.0, None, (), (), ("现金未知或无效",))
    total, cash = float(account.total_asset), float(account.cash)
    held_values: dict[str, float] = {}
    sectors = dict(sector_by_code or {})
    sector_values: dict[str, float] = {}
    for p in account.positions:
        if (not p.code or p.code in held_values or not isfinite(float(p.shares))
                or not isfinite(float(p.cost)) or p.shares <= 0 or p.cost <= 0
                or p.market_price is None or not isfinite(float(p.market_price))
                or p.market_price <= 0):
            return AllocationPlan(False, total, cash, 0.0, None, (), (), (f"现有持仓数据异常：{p.code!r}",))
        value = float(p.shares) * float(p.market_price)
        if not isfinite(value):
            return AllocationPlan(False, total, cash, 0.0, None, (), (), (f"现有持仓市值无效：{p.code!r}",))
        held_values[p.code] = value
        sector = sectors.get(p.code)
        if isinstance(sector, str) and sector.strip():
            sector_values[sector.strip()] = sector_values.get(sector.strip(), 0.0) + value
    held_value = sum(held_values.values())
    if not isfinite(held_value):
        return AllocationPlan(False, total, cash, 0.0, None, (), (), ("持仓总市值计算结果无效",))
    combined_value = cash + held_value
    if not isfinite(combined_value):
        return AllocationPlan(False, total, cash, 0.0, None, (), (), ("现金与持仓市值计算结果无效",))
    if combined_value - total > total * 0.05:
        return AllocationPlan(False, total, cash, 0.0, None, (), (), ("现金与持仓市值明显超过总资产",))
    current_exposure = held_value / total
    if not isfinite(current_exposure):
        return AllocationPlan(False, total, cash, 0.0, None, (), (), ("当前总敞口计算结果无效",))
    if current_exposure > cfg.max_total_exposure + 1e-12:
        return AllocationPlan(False, total, cash, 0.0, current_exposure, (), (), ("当前总敞口已超过配置上限，禁止新增配置",))

    rejected: list[str] = []
    warnings: list[str] = []
    lines: list[AllocationLine] = []
    seen: set[str] = set()
    valid_candidates: list[AllocationCandidate] = []
    for c in candidates:
        if not isinstance(c, AllocationCandidate):
            rejected.append(f"候选对象类型无效：{c!r}")
            continue
        if not isinstance(c.code, str) or not c.code.strip() or c.code in seen:
            rejected.append(f"候选证券代码为空或重复：{c.code!r}")
            continue
        seen.add(c.code)
        vals = (c.score, c.entry_price, c.stop_price)
        if (any(not _finite_number(value) for value in vals)
                or float(c.entry_price) <= 0 or float(c.stop_price) <= 0
                or float(c.stop_price) >= float(c.entry_price)):
            rejected.append(f"{c.code}：评分、买入价或止损价无效")
            continue
        score, entry_price, stop_price = (float(value) for value in vals)
        if score <= 0:
            rejected.append(f"{c.code}：评分不为正")
            continue
        if c.code in held_values:
            rejected.append(f"{c.code}：已有持仓，不建立第二个买点仓位")
            continue
        if max_sector_exposure is not None and not (isinstance(c.sector, str) and c.sector.strip()):
            rejected.append(f"{c.code}：行业未知，启用行业上限时拒绝配置")
            continue
        valid_candidates.append(AllocationCandidate(c.code, score, entry_price, stop_price, c.sector))

    pair_correlations: dict[frozenset[str], float] = {}
    for pair in correlations:
        if (not isinstance(pair, CorrelationPair)
                or not isinstance(pair.left, str) or not pair.left.strip()
                or not isinstance(pair.right, str) or not pair.right.strip()
                or pair.left == pair.right or not _finite_number(pair.correlation)
                or not -1 <= float(pair.correlation) <= 1):
            return AllocationPlan(False, total, cash, 0.0, current_exposure, (), (), ("相关性输入无效",))
        key = frozenset((pair.left, pair.right))
        pair_correlations[key] = max(pair_correlations.get(key, -1.0), float(pair.correlation))

    active_symbols = set(held_values)
    remaining_cash = cash
    planned = 0.0
    exposure_value = held_value
    for c in sorted(valid_candidates, key=lambda x: (-x.score, x.code)):
        warnings_for_line: list[str] = []
        known_correlations = [pair_correlations[frozenset((c.code, other))]
                              for other in active_symbols
                              if frozenset((c.code, other)) in pair_correlations]
        corr = max(known_correlations) if known_correlations else None
        risk_multiplier = 1.0
        if corr is not None and corr >= high_correlation_threshold:
            risk_multiplier = 0.5
            warnings_for_line.append(f"与现有/已分配持仓高相关({corr:.2f})，单笔风险预算折半")
        elif active_symbols:
            warnings_for_line.append("缺少与现有/已分配持仓的有效相关性数据，未应用相关性折减")
        risk_budget = total * cfg.risk_per_trade * risk_multiplier
        if not isfinite(risk_budget):
            rejected.append(f"{c.code}：风险预算计算结果无效")
            continue
        # Match CentralRiskRevaluationService: size against stop loss plus
        # estimated fees and slippage, so admission cannot reject a full-sized
        # allocation merely because execution costs push it above the risk cap.
        per_share_risk = (c.entry_price - c.stop_price
                          + c.entry_price * (estimated_fee_rate + slippage_rate))
        shares_by_risk_raw = risk_budget / per_share_risk
        if not isfinite(shares_by_risk_raw):
            rejected.append(f"{c.code}：风险预算对应股数无效")
            continue
        shares_by_risk = int(shares_by_risk_raw)
        single_cap_value = max(0.0, total * cfg.max_single_name - held_values.get(c.code, 0.0))
        total_cap_value = max(0.0, total * cfg.max_total_exposure - exposure_value)
        sector = c.sector.strip() if isinstance(c.sector, str) and c.sector.strip() else None
        sector_cap_value = float("inf")
        if max_sector_exposure is not None and sector is not None:
            sector_cap_value = max(0.0, total * max_sector_exposure - sector_values.get(sector, 0.0))
        max_value = min(remaining_cash, single_cap_value, total_cap_value, sector_cap_value)
        shares_by_value_raw = max_value / c.entry_price
        if not isfinite(shares_by_value_raw):
            shares_by_value = MAX_ORDER_SHARES
        else:
            shares_by_value = min(MAX_ORDER_SHARES, int(shares_by_value_raw))
        shares = min(shares_by_risk, shares_by_value, MAX_ORDER_SHARES)
        shares = (shares // cfg.lot_size) * cfg.lot_size
        if shares <= 0:
            rejected.append(f"{c.code}：现金、仓位上限或单笔风险预算不足一个交易单位")
            continue
        value = shares * c.entry_price
        risk = shares * per_share_risk
        if (not isfinite(value) or not isfinite(risk) or value > max_value
                or value > remaining_cash):
            rejected.append(f"{c.code}：资金或风险计算结果无效")
            continue
        remaining_cash -= value
        planned += value
        exposure_value += value
        active_symbols.add(c.code)
        if sector:
            sector_values[sector] = sector_values.get(sector, 0.0) + value
        lines.append(AllocationLine(
            c.code, shares, c.entry_price, round(value, 2), round(risk, 2),
            round(exposure_value / total, 6),
            round(sector_values[sector] / total, 6) if sector else None,
            c.score, tuple(warnings_for_line),
        ))
    if any(line.warnings for line in lines):
        warnings.append("部分候选存在相关性或数据完整性提示，详见配置明细")
    return AllocationPlan(
        True, total, round(cash, 2), round(planned, 2), round(exposure_value / total, 6),
        tuple(lines), tuple(rejected), tuple(warnings), True,
    )

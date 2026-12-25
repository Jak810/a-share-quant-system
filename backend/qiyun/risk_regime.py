"""多维市场风险状态与风险预算建议；仅给出上限建议，不覆盖账户硬风控。"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from numbers import Integral, Real
from typing import Mapping


@dataclass(frozen=True)
class RegimeAssessment:
    label: str
    risk_multiplier: float
    breadth_ratio: float | None
    limit_down_pressure: float | None
    volatility20: float
    reasons: tuple[str, ...]
    data_sufficient: bool


def _finite_number(value: object) -> bool:
    """Accept finite real numbers, but never bool or numeric-looking strings."""
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def assess_market_risk(benchmark_label: str, volatility20: float,
                       breadth: Mapping | None = None,
                       min_breadth_samples: int = 1000) -> RegimeAssessment:
    """benchmark_label: risk_on/neutral/risk_off; breadth需提供valid_count、advance_ratio、limit_down。

    缺少市场宽度时明确降级为基准指数模式；样本不足时不把局部样本冒充全市场。
    所有阈值均为透明工程初值，须用样本外数据校准。
    """
    if not isinstance(benchmark_label, str) or benchmark_label not in {"risk_on", "neutral", "risk_off"}:
        raise ValueError("未知基准市场状态")
    if not _finite_number(volatility20) or float(volatility20) < 0:
        raise ValueError("20日波动率必须为非负有限数，且不能是布尔值")
    if (isinstance(min_breadth_samples, bool)
            or not isinstance(min_breadth_samples, Integral)
            or min_breadth_samples <= 0):
        raise ValueError("最低市场宽度样本数必须为正整数")
    base = {"risk_on": 1.0, "neutral": 0.5, "risk_off": 0.0}[benchmark_label]
    reasons = [f"基准趋势状态：{benchmark_label}"]
    advance = limit_down_pressure = None
    sufficient = False
    if breadth is None:
        reasons.append("未提供全市场宽度，采用基准指数降级判断")
    else:
        try:
            count = breadth["valid_count"]
            advance_value = breadth["advance_ratio"]
            limit_down = breadth["limit_down"]
        except (KeyError, TypeError):
            raise ValueError("市场宽度必须包含valid_count、advance_ratio、limit_down")
        if (isinstance(count, bool) or not isinstance(count, Integral)
                or isinstance(limit_down, bool) or not isinstance(limit_down, Integral)
                or not _finite_number(advance_value)):
            raise ValueError("市场宽度数量必须为整数，涨幅比例必须为有限数值")
        count, limit_down = int(count), int(limit_down)
        advance = float(advance_value)
        if (count < 0 or limit_down < 0 or limit_down > count
                or not 0 <= advance <= 1):
            raise ValueError("市场宽度字段超出有效范围")
        sufficient = count >= min_breadth_samples
        if not sufficient:
            reasons.append(f"市场宽度样本仅{count}只，低于{min_breadth_samples}只门槛，不用于全市场确认")
        else:
            limit_down_pressure = limit_down / count
            if advance < 0.20:
                base = min(base, 0.25)
                reasons.append("全市场上涨家数比例低于20%，压低风险预算")
            elif advance > 0.70 and base > 0:
                base = min(base, 0.75)
                reasons.append("上涨家数比例超过70%，仍保留风险预算上限")
            if limit_down_pressure >= 0.01:
                base = 0.0
                reasons.append("跌停压力达到有效样本的1%，暂停新增风险")
            elif limit_down_pressure >= 0.003:
                base = min(base, 0.25)
                reasons.append("跌停压力升高，风险预算降至低档")
    if volatility20 >= 0.05:
        base = 0.0
        reasons.append("20日波动率达到5%，触发市场波动风险暂停新增风险")
    elif volatility20 >= 0.035:
        base *= 0.5
        reasons.append("20日波动率达到3.5%，风险预算减半")
    label = "extreme_risk" if base == 0 and (volatility20 >= 0.05 or (limit_down_pressure or 0) >= 0.01) else (
        "risk_off" if base == 0 else "defensive" if base <= 0.25 else "neutral" if base <= 0.5 else "risk_on")
    return RegimeAssessment(label, round(max(0.0, min(1.0, base)), 4), advance,
                            limit_down_pressure, float(volatility20), tuple(reasons), sufficient)

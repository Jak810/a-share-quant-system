"""Daily portfolio performance analytics for research backtests.

Inputs must be an already marked-to-market equity curve. This module does not
infer missing prices, manufacture benchmark observations, or authorize trading.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite, sqrt
from numbers import Real
from statistics import mean, stdev
from typing import Sequence


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值") from None
    if not isfinite(result):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值")
    return result


@dataclass(frozen=True)
class PerformanceMetrics:
    observations: int
    total_return: float
    annualized_return: float
    annualized_volatility: float
    sharpe: float | None
    max_drawdown: float
    calmar: float | None
    benchmark_return: float | None
    excess_return: float | None
    beta: float | None
    information_ratio: float | None


def evaluate_daily_performance(
    dates: Sequence[date],
    equity: Sequence[float],
    *,
    initial_equity: float,
    benchmark_returns: Sequence[float] | None = None,
    risk_free_rate_annual: float = 0.0,
    periods_per_year: int = 252,
) -> PerformanceMetrics:
    """Score daily marked-to-market equity against optional same-date benchmark returns.

    Benchmark values are decimal daily returns and must be aligned one-for-one
    with dates. No implicit forward-fill or date intersection is performed.
    """
    if len(dates) != len(equity) or not dates:
        raise ValueError("日期与权益序列必须等长且非空")
    if any(not isinstance(d, date) for d in dates):
        raise ValueError("日期必须为date类型")
    if any(dates[i] >= dates[i + 1] for i in range(len(dates) - 1)):
        raise ValueError("日期必须严格递增且不得重复")
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year <= 0:
        raise ValueError("年化周期数必须为正整数")
    start = _number(initial_equity, "initial_equity")
    rf = _number(risk_free_rate_annual, "risk_free_rate_annual")
    if start <= 0 or rf <= -1:
        raise ValueError("初始权益必须为正，年化无风险利率必须大于-100%")
    values = tuple(_number(x, "equity") for x in equity)
    if any(x <= 0 for x in values):
        raise ValueError("权益必须始终为正数")
    prior = start
    returns = []
    levels = [start]
    for value in values:
        r = value / prior - 1.0
        if not isfinite(r) or r <= -1:
            raise ValueError("权益变化产生无效收益率")
        returns.append(r)
        levels.append(value)
        prior = value

    growth = values[-1] / start
    if not isfinite(growth) or growth <= 0:
        raise ValueError("累计权益倍数溢出或无效")
    total = growth - 1.0
    try:
        annualized = growth ** (periods_per_year / len(returns)) - 1.0
    except OverflowError:
        raise ValueError("年化收益计算溢出，拒绝生成无效结果") from None
    peak = levels[0]
    drawdown = 0.0
    for level in levels[1:]:
        peak = max(peak, level)
        drawdown = max(drawdown, (peak - level) / peak)
    volatility = stdev(returns) * sqrt(periods_per_year) if len(returns) > 1 else 0.0
    daily_rf = (1.0 + rf) ** (1.0 / periods_per_year) - 1.0
    excess = [r - daily_rf for r in returns]
    sharpe = mean(excess) / stdev(returns) * sqrt(periods_per_year) if len(returns) > 1 and stdev(returns) > 0 else None
    calmar = annualized / drawdown if drawdown > 0 else None

    bench_return = active_return = beta = information = None
    if benchmark_returns is not None:
        if len(benchmark_returns) != len(dates):
            raise ValueError("基准收益必须与日期逐日一一对应")
        benchmark = tuple(_number(x, "benchmark_return") for x in benchmark_returns)
        if any(x <= -1 for x in benchmark):
            raise ValueError("基准单期收益必须大于-100%")
        bench_growth = 1.0
        for r in benchmark:
            bench_growth *= 1.0 + r
            if not isfinite(bench_growth):
                raise ValueError("基准复利计算溢出")
        bench_return = bench_growth - 1.0
        active = [a - b for a, b in zip(returns, benchmark)]
        active_return = total - bench_return
        if len(returns) > 1:
            bench_var = stdev(benchmark) ** 2
            if bench_var > 0:
                beta = sum((a - mean(returns)) * (b - mean(benchmark))
                           for a, b in zip(returns, benchmark)) / ((len(returns) - 1) * bench_var)
            active_vol = stdev(active)
            if active_vol > 0:
                information = mean(active) / active_vol * sqrt(periods_per_year)

    outputs = (total, annualized, volatility, drawdown)
    optional = (sharpe, calmar, bench_return, active_return, beta, information)
    if any(not isfinite(x) for x in outputs) or any(x is not None and not isfinite(x) for x in optional):
        raise ValueError("绩效指标发生数值溢出，拒绝生成无效结果")
    return PerformanceMetrics(len(returns), total, annualized, volatility, sharpe,
                              drawdown, calmar, bench_return, active_return, beta, information)

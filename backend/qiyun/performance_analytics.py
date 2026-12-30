"""Extended research performance analytics.

Ranking never uses total return alone. Metrics reuse the existing daily
performance engine and add Sortino, win rate, profit factor, expectancy,
turnover, costs, slippage, exposure and liquidity.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Sequence

from .performance import evaluate_daily_performance


@dataclass(frozen=True)
class ExtendedPerformance:
    total_return: float
    max_drawdown: float
    sharpe: float | None
    sortino: float | None
    calmar: float | None
    win_rate: float
    profit_factor: float | None
    expectancy: float
    turnover: float
    total_costs: float
    total_slippage: float
    average_exposure: float
    liquidity_score: float
    regime: str
    out_of_sample: bool
    ranking_score: float


def _downside_deviation(returns: Sequence[float]) -> float:
    downside = [min(0.0, value) for value in returns]
    if len(downside) < 2:
        return 0.0
    return stdev(downside)


def evaluate_extended_performance(
    dates: Sequence[date],
    equity: Sequence[float],
    *,
    initial_equity: float,
    trade_pnls: Sequence[float] = (),
    turnover: float = 0.0,
    total_costs: float = 0.0,
    total_slippage: float = 0.0,
    exposures: Sequence[float] = (),
    liquidity_score: float = 1.0,
    regime: str = "unspecified",
    out_of_sample: bool = False,
) -> ExtendedPerformance:
    base = evaluate_daily_performance(dates, equity, initial_equity=initial_equity)
    prior = initial_equity
    returns = []
    for value in equity:
        returns.append(value / prior - 1.0)
        prior = value
    downside = _downside_deviation(returns)
    sortino = (mean(returns) / downside * sqrt(252)) if downside > 0 else None
    wins = [pnl for pnl in trade_pnls if pnl > 0]
    losses = [-pnl for pnl in trade_pnls if pnl < 0]
    win_rate = (len(wins) / len(trade_pnls)) if trade_pnls else 0.0
    profit_factor = (sum(wins) / sum(losses)) if losses and sum(losses) > 0 else None
    expectancy = mean(trade_pnls) if trade_pnls else 0.0
    exposure = mean(exposures) if exposures else 0.0
    # Composite ranking: risk-adjusted, cost-aware, never total return alone.
    ranking = 0.0
    if base.sharpe is not None:
        ranking += base.sharpe
    if sortino is not None:
        ranking += 0.5 * sortino
    ranking -= base.max_drawdown
    ranking -= min(1.0, total_costs / max(initial_equity, 1.0))
    ranking -= min(1.0, turnover)
    ranking += 0.25 * liquidity_score
    vol = stdev(returns) if len(returns) > 1 else 0.0
    ranking -= vol
    if not out_of_sample:
        ranking -= 0.25
    values = (ranking, win_rate, expectancy, turnover, total_costs, total_slippage, exposure, liquidity_score)
    if any(not isfinite(value) for value in values):
        raise ValueError("扩展绩效指标必须为有限数值")
    return ExtendedPerformance(
        base.total_return, base.max_drawdown, base.sharpe, sortino, base.calmar,
        win_rate, profit_factor, expectancy, turnover, total_costs, total_slippage,
        exposure, liquidity_score, regime, out_of_sample, ranking,
    )


def rank_strategies(rows: Sequence[ExtendedPerformance]) -> tuple[int, ...]:
    order = sorted(range(len(rows)), key=lambda i: (-rows[i].ranking_score, rows[i].max_drawdown, i))
    ranks = [0] * len(rows)
    for rank, index in enumerate(order, 1):
        ranks[index] = rank
    return tuple(ranks)

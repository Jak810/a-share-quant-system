"""Comparable single-security baseline strategy experiments.

All strategies use the same daily bars, fixed lot size, fee schedule, cash,
next-session execution rules and chronological partitions. This deliberately
does not pretend to be a multi-security portfolio allocator.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from math import isfinite
from typing import Callable, Sequence

from .backtest import BacktestCorporateAction, EventBacktester, FeeSchedule, HistoricalBar
from .signals import (
    close_breakout_orders,
    mean_reversion_orders,
    sma_crossover_orders,
    time_series_momentum_orders,
)


@dataclass(frozen=True)
class StrategyPeriodMetrics:
    start: date
    end_exclusive: date
    net_return: float
    max_drawdown: float
    trade_count: int
    total_fees: float
    total_slippage_cost: float
    rejected_orders: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class StrategyComparison:
    strategy: str
    train: StrategyPeriodMetrics
    validation: StrategyPeriodMetrics
    test: StrategyPeriodMetrics
    validation_rank: int = 0


def _metrics(start: date, end: date, report) -> StrategyPeriodMetrics:
    return StrategyPeriodMetrics(
        start, end, report.net_return, report.max_drawdown, report.trade_count,
        report.total_fees, report.total_slippage_cost,
        tuple(sorted(report.rejected_orders.items())),
    )




def _adjusted_signal_bars(
    bars: Sequence[HistoricalBar],
    corporate_actions: Sequence[BacktestCorporateAction],
) -> tuple[HistoricalBar, ...]:
    """Put historical closes on a common ex-action basis for scale-invariant signals.

    Baseline signal families use only relative price relationships (moving
    averages, return signs, rolling z-scores and breakouts). Applying a future
    action's factor uniformly to all observations before that action leaves
    pre-ex-date signal decisions invariant, while preventing a split/dividend
    gap from creating a false signal on and after the ex-date. Execution always
    uses the untouched raw bars.
    """
    if any(not isinstance(action, BacktestCorporateAction) for action in corporate_actions):
        raise TypeError("corporate_actions必须为BacktestCorporateAction序列")
    if not corporate_actions:
        return tuple(bars)
    codes = {bar.code for bar in bars}
    if len(codes) != 1:
        raise ValueError("公司行为信号调整当前只接受单一证券")
    action_ids = [action.action_id for action in corporate_actions]
    action_keys = [(action.code, action.effective_date) for action in corporate_actions]
    if len(set(action_ids)) != len(action_ids):
        raise ValueError("重复公司行为action_id")
    if len(set(action_keys)) != len(action_keys):
        raise ValueError("同一证券同一除权日存在重复公司行为")
    ordered = tuple(sorted(bars, key=lambda bar: bar.timestamp))
    factors: list[tuple[date, float]] = []
    for action in corporate_actions:
        if action.code not in codes:
            raise ValueError("公司行为证券与基准行情不一致")
        indices = [index for index, bar in enumerate(ordered)
                   if bar.timestamp.date() == action.effective_date]
        if len(indices) != 1 or indices[0] == 0:
            raise ValueError("公司行为除权日必须有唯一行情且存在前收盘")
        previous_close = ordered[indices[0] - 1].close
        if action.cash_dividend_per_share >= previous_close:
            raise ValueError("现金分红不得达到或超过除权日前收盘价")
        factor = (
            action.split_denominator / action.split_numerator
            * (previous_close - action.cash_dividend_per_share) / previous_close
        )
        if not isfinite(factor) or factor <= 0:
            raise ValueError("公司行为信号价格调整因子无效")
        factors.append((action.effective_date, factor))

    adjusted: list[HistoricalBar] = []
    for bar in ordered:
        factor = 1.0
        bar_day = bar.timestamp.date()
        for effective_date, action_factor in factors:
            if bar_day < effective_date:
                factor *= action_factor
        if not isfinite(factor) or factor <= 0:
            raise ValueError("累计公司行为信号价格调整因子无效")
        adjusted.append(replace(
            bar,
            open=bar.open * factor,
            close=bar.close * factor,
        ))
    return tuple(adjusted)

def run_baseline_strategy_comparison(
    bars: Sequence[HistoricalBar],
    *,
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule,
    quantity: int = 100,
    corporate_actions: Sequence[BacktestCorporateAction] = (),
    sma_fast: int = 5,
    sma_slow: int = 20,
    momentum_lookback: int = 20,
    mean_reversion_lookback: int = 20,
    mean_reversion_entry_z: float = 1.5,
    mean_reversion_exit_z: float = 0.0,
    breakout_entry_lookback: int = 20,
    breakout_exit_lookback: int = 10,
) -> tuple[StrategyComparison, ...]:
    """Compare four long-only baselines on one security and identical periods.

    Each period is [start, end). Bars before start remain visible for indicator
    warm-up, but only period signals are admitted. Bars on end or later are
    excluded from the backtest, so a signal cannot fill on the next partition's
    boundary. Every period starts with fresh cash and no carried position.

    Ranking uses validation net return only (then validation drawdown and
    strategy name as deterministic tie-breakers). Test results never affect
    ranking. This is a single-security signal comparison, not a portfolio test
    or a profitability claim.
    """
    if not bars:
        raise ValueError("历史行情不能为空")
    if any(type(x) is not date for x in (train_end, validation_end, test_end)):
        raise ValueError("分段边界必须为date")
    if not train_end < validation_end < test_end:
        raise ValueError("必须满足train_end < validation_end < test_end")
    if isinstance(initial_cash, bool) or not isinstance(initial_cash, (int, float)):
        raise ValueError("initial_cash必须为有限正数")
    if not isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash必须为有限正数")
    if not isinstance(fees, FeeSchedule):
        raise TypeError("fees必须为FeeSchedule")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0 or quantity % 100:
        raise ValueError("A股股票基准订单数量必须为正数且为100股整数倍")

    codes = {bar.code for bar in bars}
    if len(codes) != 1:
        raise ValueError("基准策略横向比较当前只接受单一证券，避免伪装成组合资金分配")
    timestamps = [bar.timestamp for bar in bars]
    if timestamps != sorted(timestamps) or len(set(timestamps)) != len(timestamps):
        raise ValueError("行情时间戳必须严格递增且不得重复")
    dates = [stamp.date() for stamp in timestamps]
    if len(set(dates)) != len(dates):
        raise ValueError("单证券行情每个交易日只能有一根日K")
    first_date, last_date = dates[0], dates[-1]
    if not first_date < train_end < validation_end < test_end <= last_date:
        raise ValueError("行情必须覆盖训练、验证和测试区间边界")

    signal_bars = _adjusted_signal_bars(bars, corporate_actions)
    strategies: tuple[tuple[str, Callable[[], tuple]], ...] = (
        ("sma_crossover", lambda: sma_crossover_orders(
            signal_bars, fast_window=sma_fast, slow_window=sma_slow, quantity=quantity)),
        ("time_series_momentum", lambda: time_series_momentum_orders(
            signal_bars, lookback=momentum_lookback, quantity=quantity)),
        ("mean_reversion", lambda: mean_reversion_orders(
            signal_bars, lookback=mean_reversion_lookback,
            entry_z=mean_reversion_entry_z, exit_z=mean_reversion_exit_z,
            quantity=quantity)),
        ("close_breakout", lambda: close_breakout_orders(
            signal_bars, entry_lookback=breakout_entry_lookback,
            exit_lookback=breakout_exit_lookback, quantity=quantity)),
    )
    periods = (
        (first_date, train_end, True),
        (train_end, validation_end, False),
        (validation_end, test_end, False),
    )
    unranked: list[StrategyComparison] = []
    for name, generate in strategies:
        orders = generate()
        results = []
        for start, end, include_start in periods:
            eligible = tuple(
                order for order in orders
                if (order.signal_at.date() >= start if include_start
                    else order.signal_at.date() > start)
                and order.signal_at.date() < end
            )
            visible_bars = tuple(bar for bar in bars if bar.timestamp.date() < end)
            period_actions = tuple(
                action for action in corporate_actions
                if start <= action.effective_date < end
            )
            report = EventBacktester(initial_cash, fees).run(
                visible_bars, eligible, period_actions
            )
            results.append(_metrics(start, end, report))
        unranked.append(StrategyComparison(name, *results))

    ranked = sorted(
        unranked,
        key=lambda item: (
            -item.validation.net_return,
            item.validation.max_drawdown,
            item.strategy,
        ),
    )
    return tuple(
        StrategyComparison(item.strategy, item.train, item.validation, item.test, rank)
        for rank, item in enumerate(ranked, 1)
    )

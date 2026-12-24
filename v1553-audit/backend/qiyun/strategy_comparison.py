"""Comparable single-security baseline strategy experiments.

All strategies use the same daily bars, fixed lot size, fee schedule, cash,
next-session execution rules and chronological partitions. This deliberately
does not pretend to be a multi-security portfolio allocator.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Callable, Sequence

from .backtest import BacktestOrder, EventBacktester, FeeSchedule, HistoricalBar
from .ledger import Side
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


def _strategy_state(
    name: str,
    history: Sequence[HistoricalBar],
    *,
    sma_fast: int,
    sma_slow: int,
    momentum_lookback: int,
    mean_reversion_lookback: int,
    mean_reversion_entry_z: float,
    mean_reversion_exit_z: float,
    breakout_entry_lookback: int,
    breakout_exit_lookback: int,
) -> bool | None:
    """Return the strategy's active/flat state at the last completed bar."""
    closes = [bar.close for bar in history]
    if name == "sma_crossover":
        if len(closes) < sma_slow:
            return None
        fast = sum(closes[-sma_fast:]) / sma_fast
        slow = sum(closes[-sma_slow:]) / sma_slow
        return fast > slow
    if name == "time_series_momentum":
        if len(closes) <= momentum_lookback:
            return None
        return closes[-1] > closes[-momentum_lookback - 1]
    if name == "mean_reversion":
        if len(closes) < mean_reversion_lookback:
            return None
        from math import sqrt
        active = False
        for index in range(mean_reversion_lookback - 1, len(closes)):
            window = closes[index - mean_reversion_lookback + 1:index + 1]
            mean = sum(window) / mean_reversion_lookback
            variance = sum((value - mean) ** 2 for value in window) / mean_reversion_lookback
            if variance == 0:
                continue
            zscore = (closes[index] - mean) / sqrt(variance)
            active = (zscore <= -mean_reversion_entry_z if not active
                      else zscore < mean_reversion_exit_z)
        return active
    if name == "close_breakout":
        first_index = max(breakout_entry_lookback, breakout_exit_lookback)
        if len(closes) <= first_index:
            return None
        active = False
        for index in range(first_index, len(closes)):
            prior_high = max(closes[index - breakout_entry_lookback:index])
            prior_low = min(closes[index - breakout_exit_lookback:index])
            active = (closes[index] > prior_high if not active
                      else closes[index] >= prior_low)
        return active
    raise ValueError(f"unsupported baseline strategy: {name}")


def run_baseline_strategy_comparison(
    bars: Sequence[HistoricalBar],
    *,
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule,
    quantity: int = 100,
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

    strategies: tuple[tuple[str, Callable[[], tuple]], ...] = (
        ("sma_crossover", lambda: sma_crossover_orders(
            bars, fast_window=sma_fast, slow_window=sma_slow, quantity=quantity)),
        ("time_series_momentum", lambda: time_series_momentum_orders(
            bars, lookback=momentum_lookback, quantity=quantity)),
        ("mean_reversion", lambda: mean_reversion_orders(
            bars, lookback=mean_reversion_lookback,
            entry_z=mean_reversion_entry_z, exit_z=mean_reversion_exit_z,
            quantity=quantity)),
        ("close_breakout", lambda: close_breakout_orders(
            bars, entry_lookback=breakout_entry_lookback,
            exit_lookback=breakout_exit_lookback, quantity=quantity)),
    )
    state_parameters = dict(
        sma_fast=sma_fast, sma_slow=sma_slow,
        momentum_lookback=momentum_lookback,
        mean_reversion_lookback=mean_reversion_lookback,
        mean_reversion_entry_z=mean_reversion_entry_z,
        mean_reversion_exit_z=mean_reversion_exit_z,
        breakout_entry_lookback=breakout_entry_lookback,
        breakout_exit_lookback=breakout_exit_lookback,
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
            eligible = [
                order for order in orders
                if (order.signal_at.date() >= start if include_start
                    else order.signal_at.date() > start)
                and order.signal_at.date() < end
            ]
            # Each partition has a fresh ledger. Seed that ledger from the
            # strategy state known at its last pre-partition completed bar.
            # For the first partition, seed at the first bar with a defined
            # indicator state; no state is guessed before warm-up is complete.
            if include_start:
                anchor_index = next((
                    index for index in range(len(bars))
                    if _strategy_state(name, bars[:index + 1], **state_parameters) is not None
                ), None)
            else:
                anchor_index = max(
                    (index for index, bar in enumerate(bars)
                     if bar.timestamp.date() <= start),
                    default=None,
                )
            if anchor_index is not None:
                anchor_history = bars[:anchor_index + 1]
                active = _strategy_state(name, anchor_history, **state_parameters)
                anchor = bars[anchor_index]
                if active is True:
                    eligible.append(BacktestOrder(
                        order_id=f"segment-seed-{name}-{start.isoformat()}",
                        code=anchor.code,
                        side=Side.BUY,
                        quantity=quantity,
                        signal_at=anchor.timestamp,
                        source="segment-state-seed",
                    ))
            visible_bars = tuple(bar for bar in bars if bar.timestamp.date() < end)
            report = EventBacktester(initial_cash, fees).run(visible_bars, eligible)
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

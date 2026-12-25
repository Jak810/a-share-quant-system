"""Leakage-aware baseline signal generators for A-share daily-bar research.

Signals are timestamped at the completed bar. EventBacktester is responsible
for next-session execution and exchange/ledger constraints.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from .backtest import BacktestOrder, HistoricalBar
from .ledger import Side


def sma_crossover_orders(
    bars: Iterable[HistoricalBar],
    *,
    fast_window: int = 5,
    slow_window: int = 20,
    quantity: int = 100,
    source: str = "sma-crossover-research",
) -> tuple[BacktestOrder, ...]:
    """Generate long-only buy/sell crossover orders from completed daily closes.

    The moving averages at session D use closes no later than D. The resulting
    order's signal_at is D, so EventBacktester can only fill it on a later
    session. This is a transparent baseline, not a profitability claim.
    """
    for value, name in ((fast_window, "fast_window"), (slow_window, "slow_window"),
                        (quantity, "quantity")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name}必须为整数")
    if fast_window < 1 or slow_window <= fast_window:
        raise ValueError("均线窗口必须满足1 <= fast_window < slow_window")
    if quantity <= 0 or quantity % 100:
        raise ValueError("A股股票基准订单数量必须为正数且为100股整数倍")
    if not isinstance(source, str) or not source.strip() or source != source.strip():
        raise ValueError("source必须为规范的非空字符串")

    grouped: dict[str, list[HistoricalBar]] = defaultdict(list)
    for bar in bars:
        if not isinstance(bar, HistoricalBar):
            raise TypeError("bars只能包含HistoricalBar")
        grouped[bar.code].append(bar)

    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        history.sort(key=lambda x: x.timestamp)
        if any(history[i].timestamp == history[i + 1].timestamp for i in range(len(history) - 1)):
            raise ValueError(f"{code}存在重复交易日K线")
        closes = [bar.close for bar in history]
        previous_state: bool | None = None
        for index in range(slow_window - 1, len(history)):
            fast = sum(closes[index - fast_window + 1:index + 1]) / fast_window
            slow = sum(closes[index - slow_window + 1:index + 1]) / slow_window
            state = fast > slow
            if previous_state is not None and state != previous_state:
                side = Side.BUY if state else Side.SELL
                signal_bar = history[index]
                orders.append(BacktestOrder(
                    order_id=f"sma-{code}-{signal_bar.timestamp.date().isoformat()}-{side.value.lower()}",
                    code=code,
                    side=side,
                    quantity=quantity,
                    signal_at=signal_bar.timestamp,
                    source=source,
                ))
            previous_state = state
    return tuple(sorted(orders, key=lambda x: (x.signal_at, x.code, x.order_id)))


def time_series_momentum_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, quantity: int = 100,
    source: str = "time-series-momentum-research",
) -> tuple[BacktestOrder, ...]:
    """Long-only time-series momentum regime-change signals from completed closes."""
    for value, name in ((lookback, "lookback"), (quantity, "quantity")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name}必须为整数")
    if lookback < 1:
        raise ValueError("lookback必须为正整数")
    if quantity <= 0 or quantity % 100:
        raise ValueError("A股股票基准订单数量必须为正数且为100股整数倍")
    if not isinstance(source, str) or not source.strip() or source != source.strip():
        raise ValueError("source必须为规范的非空字符串")
    grouped: dict[str, list[HistoricalBar]] = defaultdict(list)
    for bar in bars:
        if not isinstance(bar, HistoricalBar):
            raise TypeError("bars只能包含HistoricalBar")
        grouped[bar.code].append(bar)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        history.sort(key=lambda x: x.timestamp)
        if any(history[i].timestamp == history[i + 1].timestamp for i in range(len(history) - 1)):
            raise ValueError(f"{code}存在重复交易日K线")
        previous_state: bool | None = None
        for index in range(lookback, len(history)):
            state = history[index].close > history[index - lookback].close
            if previous_state is not None and state != previous_state:
                side = Side.BUY if state else Side.SELL
                signal_bar = history[index]
                orders.append(BacktestOrder(
                    order_id=f"tsm-{code}-{signal_bar.timestamp.date().isoformat()}-{side.value.lower()}",
                    code=code, side=side, quantity=quantity, signal_at=signal_bar.timestamp, source=source,
                ))
            previous_state = state
    return tuple(sorted(orders, key=lambda x: (x.signal_at, x.code, x.order_id)))

def mean_reversion_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, entry_z: float = 1.5,
    exit_z: float = 0.0, quantity: int = 100,
    source: str = "mean-reversion-research",
) -> tuple[BacktestOrder, ...]:
    """Long-only mean reversion using close-to-rolling-mean population z-score.

    The rolling window includes the completed current close. A position is
    opened when z <= -entry_z and closed when z >= exit_z. This is a simple
    close-based baseline; it does not model intraday execution or shorting.
    """
    from math import isfinite, sqrt
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback < 2:
        raise ValueError("lookback必须为不小于2的整数")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0 or quantity % 100:
        raise ValueError("A股股票基准订单数量必须为正数且为100股整数倍")
    if (isinstance(entry_z, bool) or not isinstance(entry_z, (int, float)) or not isfinite(entry_z)
            or isinstance(exit_z, bool) or not isinstance(exit_z, (int, float)) or not isfinite(exit_z)
            or entry_z <= exit_z):
        raise ValueError("必须满足有限数值 entry_z > exit_z")
    if not isinstance(source, str) or not source.strip() or source != source.strip():
        raise ValueError("source必须为规范的非空字符串")
    grouped: dict[str, list[HistoricalBar]] = defaultdict(list)
    for bar in bars:
        if not isinstance(bar, HistoricalBar): raise TypeError("bars只能包含HistoricalBar")
        grouped[bar.code].append(bar)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        history.sort(key=lambda x: x.timestamp)
        if any(history[i].timestamp == history[i + 1].timestamp for i in range(len(history)-1)):
            raise ValueError(f"{code}存在重复交易日K线")
        closes = [bar.close for bar in history]
        active = False
        for index in range(lookback - 1, len(history)):
            window = closes[index - lookback + 1:index + 1]
            mean = sum(window) / lookback
            variance = sum((value - mean) ** 2 for value in window) / lookback
            if variance == 0:
                continue
            zscore = (closes[index] - mean) / sqrt(variance)
            next_active = zscore <= -entry_z if not active else zscore < exit_z
            if next_active != active:
                side = Side.BUY if next_active else Side.SELL
                bar = history[index]
                orders.append(BacktestOrder(
                    order_id=f"mr-{code}-{bar.timestamp.date().isoformat()}-{side.value.lower()}",
                    code=code, side=side, quantity=quantity, signal_at=bar.timestamp, source=source,
                ))
            active = next_active
    return tuple(sorted(orders, key=lambda x: (x.signal_at, x.code, x.order_id)))


def close_breakout_orders(
    bars: Iterable[HistoricalBar], *, entry_lookback: int = 20, exit_lookback: int = 10,
    quantity: int = 100, source: str = "close-breakout-research",
) -> tuple[BacktestOrder, ...]:
    """Long-only close breakout above prior highs; exit below prior range lows.

    The current completed close is compared only with preceding observations;
    the current bar is excluded from both reference ranges.
    """
    for value, name in ((entry_lookback, "entry_lookback"),
                        (exit_lookback, "exit_lookback"), (quantity, "quantity")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name}必须为整数")
    if entry_lookback < 1 or exit_lookback < 1:
        raise ValueError("突破窗口必须为正整数")
    if quantity <= 0 or quantity % 100:
        raise ValueError("A股股票基准订单数量必须为正数且为100股整数倍")
    if not isinstance(source, str) or not source.strip() or source != source.strip():
        raise ValueError("source必须为规范的非空字符串")
    grouped: dict[str, list[HistoricalBar]] = defaultdict(list)
    for bar in bars:
        if not isinstance(bar, HistoricalBar): raise TypeError("bars只能包含HistoricalBar")
        grouped[bar.code].append(bar)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        history.sort(key=lambda x: x.timestamp)
        if any(history[i].timestamp == history[i + 1].timestamp for i in range(len(history)-1)):
            raise ValueError(f"{code}存在重复交易日K线")
        closes = [bar.close for bar in history]
        active = False
        for index in range(max(entry_lookback, exit_lookback), len(history)):
            prior_high = max(closes[index-entry_lookback:index])
            prior_low = min(closes[index-exit_lookback:index])
            next_active = closes[index] > prior_high if not active else closes[index] >= prior_low
            if next_active != active:
                side = Side.BUY if next_active else Side.SELL
                bar = history[index]
                orders.append(BacktestOrder(
                    order_id=f"brk-{code}-{bar.timestamp.date().isoformat()}-{side.value.lower()}",
                    code=code, side=side, quantity=quantity, signal_at=bar.timestamp, source=source,
                ))
            active = next_active
    return tuple(sorted(orders, key=lambda x: (x.signal_at, x.code, x.order_id)))
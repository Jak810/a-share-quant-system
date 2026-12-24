"""Reproducible, bounded SMA parameter experiments over chronological periods.

Each period is run from fresh paper cash. Indicator warm-up bars before the
period are visible to the signal generator, but orders are admitted only when
their signal dates fall inside that period. No broker or production authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import product
from math import isfinite
from typing import Sequence

from .backtest import EventBacktester, FeeSchedule, HistoricalBar
from .signals import sma_crossover_orders


@dataclass(frozen=True)
class SmaParameters:
    fast_window: int
    slow_window: int


@dataclass(frozen=True)
class PeriodResult:
    start: date
    end: date
    net_return: float
    max_drawdown: float
    trade_count: int
    rejected_orders: tuple[tuple[str, int], ...]
    total_fees: float
    total_slippage_cost: float


@dataclass(frozen=True)
class SmaExperimentResult:
    parameters: SmaParameters
    train: PeriodResult
    validation: PeriodResult
    test: PeriodResult
    validation_rank: int = 0


def _period_result(start: date, end: date, report) -> PeriodResult:
    return PeriodResult(start, end, report.net_return, report.max_drawdown,
                        report.trade_count, tuple(sorted(report.rejected_orders.items())),
                        report.total_fees, report.total_slippage_cost)


def run_sma_parameter_grid(
    bars: Sequence[HistoricalBar],
    *,
    fast_windows: Sequence[int],
    slow_windows: Sequence[int],
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule,
    quantity: int = 100,
    max_combinations: int = 100,
) -> tuple[SmaExperimentResult, ...]:
    """Run a bounded grid; rank only by validation return, never test return.

    Signal-date windows are [first observed date, train_end),
    (train_end, validation_end), and (validation_end, test_end). Each end
    boundary is excluded so a signal cannot be counted when its next-session
    fill would fall outside the measured window. Indicator warm-up bars remain
    visible before each start. Every period starts with fresh cash and no
    carried positions; this is an isolated signal-quality experiment, not a
    continuous portfolio simulation. The final test is reported but never
    used for ranking.
    """
    if not bars:
        raise ValueError("历史行情不能为空")
    if not all(isinstance(x, date) for x in (train_end, validation_end, test_end)):
        raise ValueError("分段边界必须为date")
    if not train_end < validation_end < test_end:
        raise ValueError("必须满足train_end < validation_end < test_end")
    if isinstance(max_combinations, bool) or not isinstance(max_combinations, int) or max_combinations < 1:
        raise ValueError("max_combinations必须为正整数")
    fasts = tuple(fast_windows)
    slows = tuple(slow_windows)
    if not fasts or not slows:
        raise ValueError("参数网格不能为空")
    if len(fasts) * len(slows) > max_combinations:
        raise ValueError("参数组合超过max_combinations上限")
    if len(set(fasts)) != len(fasts) or len(set(slows)) != len(slows):
        raise ValueError("参数网格不得包含重复窗口")
    combos = tuple(product(fasts, slows))
    for fast, slow in combos:
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (fast, slow)):
            raise ValueError("均线参数必须为整数且不得为布尔值")
        if fast < 1 or slow <= fast:
            raise ValueError("每组参数必须满足1 <= fast_window < slow_window")
    dates = [bar.timestamp.date() for bar in bars]
    if dates != sorted(dates):
        raise ValueError("输入K线必须按交易日期排序")
    if len(set(dates)) < 3 or max(dates) < test_end or min(dates) > train_end:
        raise ValueError("行情必须覆盖训练、验证和测试区间")
    if len({(bar.code, bar.timestamp) for bar in bars}) != len(bars):
        raise ValueError("行情包含重复证券时间戳")

    first_date = min(dates)
    periods = ((first_date, train_end), (train_end, validation_end),
               (validation_end, test_end))
    output = []
    for fast, slow in combos:
        all_orders = sma_crossover_orders(
            bars, fast_window=fast, slow_window=slow, quantity=quantity)
        period_results = []
        for index, (start, end) in enumerate(periods):
            # Keep pre-period bars for indicator warm-up, but only admit
            # signals from the active period. The end-date signal is excluded
            # because its next-session fill lies outside the measured period.
            eligible = [o for o in all_orders
                        if (o.signal_at.date() >= start if index == 0 else o.signal_at.date() > start)
                        and o.signal_at.date() < end]
            visible_bars = [bar for bar in bars if bar.timestamp.date() <= end]
            if not visible_bars:
                raise ValueError("区间内没有可用行情")
            report = EventBacktester(initial_cash, fees).run(visible_bars, eligible)
            period_results.append(_period_result(start, end, report))
        output.append(SmaExperimentResult(SmaParameters(fast, slow), *period_results))

    # Validation-only ranking. Test metrics are deliberately not consulted.
    ranked = sorted(output, key=lambda r: (-r.validation.net_return,
                                            r.validation.max_drawdown,
                                            r.parameters.fast_window,
                                            r.parameters.slow_window))
    ranks = {(r.parameters.fast_window, r.parameters.slow_window): i + 1
             for i, r in enumerate(ranked)}
    return tuple(SmaExperimentResult(r.parameters, r.train, r.validation, r.test,
                                     ranks[(r.parameters.fast_window, r.parameters.slow_window)])
                 for r in ranked)

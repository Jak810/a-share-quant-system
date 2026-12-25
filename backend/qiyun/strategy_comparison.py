"""Comparable single-security baseline strategy experiments.

All strategies use the same daily bars, risk-based whole-lot sizing, fee
schedule, cash, next-session execution rules and chronological partitions. This deliberately
does not pretend to be a multi-security portfolio allocator.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from math import isfinite
from typing import Callable, Sequence

from .backtest import (
    BacktestCorporateAction, BacktestOrder, EventBacktester,
    FeeSchedule, FeeScheduleBook, HistoricalBar,
)
from .ledger import Side
from .models import MAX_ORDER_SHARES, RiskConfig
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
    entry_quantities: tuple[int, ...]
    daily_returns: tuple[float, ...] = ()


@dataclass(frozen=True)
class StrategyComparison:
    strategy: str
    train: StrategyPeriodMetrics
    validation: StrategyPeriodMetrics
    test: StrategyPeriodMetrics
    validation_rank: int = 0


def _metrics(start: date, end: date, report) -> StrategyPeriodMetrics:
    """Preserve realized daily equity returns for downstream statistical tests."""
    previous_equity = report.initial_cash
    daily_returns: list[float] = []
    for session_date, equity in report.equity_curve:
        if not isfinite(equity) or equity <= 0 or previous_equity <= 0:
            raise ValueError("权益曲线必须为有限正数，无法生成分段收益序列")
        daily_return = equity / previous_equity - 1.0
        if not isfinite(daily_return):
            raise ValueError("逐日收益必须为有限数值")
        if start <= session_date < end:
            daily_returns.append(daily_return)
        previous_equity = equity
    return StrategyPeriodMetrics(
        start, end, report.net_return, report.max_drawdown, report.trade_count,
        report.total_fees, report.total_slippage_cost,
        tuple(sorted(report.rejected_orders.items())),
        tuple(trade.quantity for trade in report.trades if trade.side == Side.BUY),
        tuple(daily_returns),
    )


def _adjusted_signal_bars(
    bars: Sequence[HistoricalBar],
    corporate_actions: Sequence[BacktestCorporateAction],
) -> tuple[HistoricalBar, ...]:
    """Put each security's historical prices on its common ex-action basis.

    Signal families use relative price relationships. Future action factors
    are applied uniformly to that security's pre-ex-date observations, while
    execution always uses untouched raw bars.
    """
    if any(not isinstance(action, BacktestCorporateAction) for action in corporate_actions):
        raise TypeError("corporate_actions必须为BacktestCorporateAction序列")
    if not corporate_actions:
        return tuple(bars)
    grouped: dict[str, list[HistoricalBar]] = {}
    for bar in bars:
        grouped.setdefault(bar.code, []).append(bar)
    action_ids = [action.action_id for action in corporate_actions]
    action_keys = [(action.code, action.effective_date) for action in corporate_actions]
    if len(set(action_ids)) != len(action_ids):
        raise ValueError("重复公司行为action_id")
    if len(set(action_keys)) != len(action_keys):
        raise ValueError("同一证券同一除权日存在重复公司行为")

    factors_by_code: dict[str, list[tuple[date, float]]] = {
        code: [] for code in grouped
    }
    for action in corporate_actions:
        if action.code not in grouped:
            raise ValueError("公司行为证券与基准行情不一致")
        ordered_code = sorted(grouped[action.code], key=lambda bar: bar.timestamp)
        indices = [
            index for index, bar in enumerate(ordered_code)
            if bar.timestamp.date() == action.effective_date
        ]
        if len(indices) != 1 or indices[0] == 0:
            raise ValueError("公司行为除权日必须有唯一行情且存在前收盘")
        previous_close = ordered_code[indices[0] - 1].close
        if action.cash_dividend_per_share >= previous_close:
            raise ValueError("现金分红不得达到或超过除权日前收盘价")
        factor = (
            action.split_denominator / action.split_numerator
            * (previous_close - action.cash_dividend_per_share) / previous_close
        )
        if not isfinite(factor) or factor <= 0:
            raise ValueError("公司行为信号价格调整因子无效")
        factors_by_code[action.code].append((action.effective_date, factor))

    adjusted: list[HistoricalBar] = []
    for bar in sorted(bars, key=lambda item: (item.timestamp, item.code)):
        factor = 1.0
        for effective_date, action_factor in factors_by_code[bar.code]:
            if bar.timestamp.date() < effective_date:
                factor *= action_factor
        if not isfinite(factor) or factor <= 0:
            raise ValueError("累计公司行为信号价格调整因子无效")
        adjusted.append(replace(bar, open=bar.open * factor, close=bar.close * factor))
    return tuple(adjusted)


def _risk_size_orders(
    orders,
    bars: Sequence[HistoricalBar],
    *,
    initial_cash: float,
    fees: FeeSchedule | FeeScheduleBook,
    stop_distance_pct: float,
    risk_config: RiskConfig,
) -> tuple[BacktestOrder, ...]:
    """Size long entries from risk budget, single-name/exposure caps and cash."""
    bars_by_signal = {(bar.code, bar.timestamp): bar for bar in bars}
    ordered = sorted(orders, key=lambda item: (item.signal_at, item.code, item.order_id))
    output: list[BacktestOrder] = []
    active_quantity = 0
    for order in ordered:
        if order.side == Side.BUY:
            if active_quantity:
                continue
            signal_bar = bars_by_signal.get((order.code, order.signal_at))
            if signal_bar is None:
                raise ValueError("买入信号缺少对应的已完成K线")
            next_sessions = [
                bar for bar in bars
                if bar.code == order.code and bar.timestamp.date() > order.signal_at.date()
            ]
            fee_date = (min(next_sessions, key=lambda bar: bar.timestamp).timestamp.date()
                        if next_sessions else signal_bar.timestamp.date())
            fee_schedule = (fees.for_date(fee_date)
                            if isinstance(fees, FeeScheduleBook) else fees)
            reference_price = signal_bar.close
            slippage = fee_schedule.slippage_bps / 10000
            estimated_fill = reference_price * (1 + slippage)
            per_share_risk = estimated_fill * stop_distance_pct
            risk_budget = initial_cash * risk_config.risk_per_trade
            single_name_room = initial_cash * risk_config.max_single_name
            total_exposure_room = initial_cash * risk_config.max_total_exposure
            if (not isfinite(estimated_fill) or estimated_fill <= 0
                    or not isfinite(per_share_risk) or per_share_risk <= 0
                    or any(not isfinite(value) or value < 0 for value in (
                        risk_budget, single_name_room, total_exposure_room,
                    ))):
                raise ValueError("风险仓位计算参数无效")
            by_risk = int(risk_budget / per_share_risk)
            by_single = int(single_name_room / estimated_fill)
            by_exposure = int(total_exposure_room / estimated_fill)
            max_shares = min(MAX_ORDER_SHARES, by_risk, by_single, by_exposure)
            max_units = max_shares // risk_config.lot_size

            # Enforce actual minimum commission and fees, not only a linear
            # percentage approximation, before accepting the whole-lot size.
            low, high = 0, max_units
            while low < high:
                middle = (low + high + 1) // 2
                shares = middle * risk_config.lot_size
                fee = fee_schedule.calculate(Side.BUY, shares, estimated_fill)
                total_cost = shares * estimated_fill + fee
                if isfinite(total_cost) and total_cost <= initial_cash:
                    low = middle
                else:
                    high = middle - 1
            active_quantity = low * risk_config.lot_size
            if active_quantity < risk_config.lot_size:
                active_quantity = 0
                continue
            output.append(BacktestOrder(
                order.order_id, order.code, order.side, active_quantity,
                order.signal_at, order.source,
            ))
        elif order.side == Side.SELL:
            if active_quantity <= 0:
                continue
            output.append(BacktestOrder(
                order.order_id, order.code, order.side, active_quantity,
                order.signal_at, order.source,
            ))
            active_quantity = 0
    return tuple(output)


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
    fees: FeeSchedule | FeeScheduleBook,
    stop_distance_pct: float,
    risk_config: RiskConfig | None = None,
    sma_fast: int = 5,
    sma_slow: int = 20,
    momentum_lookback: int = 20,
    mean_reversion_lookback: int = 20,
    mean_reversion_entry_z: float = 1.5,
    mean_reversion_exit_z: float = 0.0,
    breakout_entry_lookback: int = 20,
    breakout_exit_lookback: int = 10,
    corporate_actions: Sequence[BacktestCorporateAction] = (),
) -> tuple[StrategyComparison, ...]:
    """Compare four long-only baselines using explicit stop-distance risk sizing.

    Entry quantity is calculated from the signal close, stop-distance risk,
    configured per-trade risk budget, single-name/exposure caps and actual
    estimated buy fees. The sizing limits use RiskConfig's approved
    risk_per_trade, max_single_name, max_total_exposure and lot_size fields.
    The supplied stop distance is a sizing input; strategy sell signals still
    govern exits in this baseline comparator.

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
    if not isinstance(fees, (FeeSchedule, FeeScheduleBook)):
        raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")
    if (not isinstance(corporate_actions, Sequence)
            or isinstance(corporate_actions, (str, bytes))
            or any(not isinstance(item, BacktestCorporateAction) for item in corporate_actions)):
        raise TypeError("corporate_actions必须为BacktestCorporateAction序列")
    if (isinstance(stop_distance_pct, bool)
            or not isinstance(stop_distance_pct, (int, float))
            or not isfinite(stop_distance_pct) or not 0 < stop_distance_pct < 1):
        raise ValueError("stop_distance_pct必须为(0, 1)范围内的有限比例")
    if risk_config is None:
        risk_config = RiskConfig()
    if not isinstance(risk_config, RiskConfig):
        raise TypeError("risk_config必须为RiskConfig")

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
            signal_bars, fast_window=sma_fast, slow_window=sma_slow, quantity=risk_config.lot_size)),
        ("time_series_momentum", lambda: time_series_momentum_orders(
            signal_bars, lookback=momentum_lookback, quantity=risk_config.lot_size)),
        ("mean_reversion", lambda: mean_reversion_orders(
            signal_bars, lookback=mean_reversion_lookback,
            entry_z=mean_reversion_entry_z, exit_z=mean_reversion_exit_z,
            quantity=risk_config.lot_size)),
        ("close_breakout", lambda: close_breakout_orders(
            signal_bars, entry_lookback=breakout_entry_lookback,
            exit_lookback=breakout_exit_lookback, quantity=risk_config.lot_size)),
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
                    if _strategy_state(name, signal_bars[:index + 1], **state_parameters) is not None
                ), None)
            else:
                anchor_index = max(
                    (index for index, bar in enumerate(bars)
                     if bar.timestamp.date() <= start),
                    default=None,
                )
            if anchor_index is not None:
                anchor_history = signal_bars[:anchor_index + 1]
                active = _strategy_state(name, anchor_history, **state_parameters)
                anchor = bars[anchor_index]
                if active is True:
                    eligible.append(BacktestOrder(
                        order_id=f"segment-seed-{name}-{start.isoformat()}",
                        code=anchor.code,
                        side=Side.BUY,
                        quantity=risk_config.lot_size,
                        signal_at=anchor.timestamp,
                        source="segment-state-seed",
                    ))
            eligible = _risk_size_orders(
                eligible, bars,
                initial_cash=initial_cash,
                fees=fees,
                stop_distance_pct=float(stop_distance_pct),
                risk_config=risk_config,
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

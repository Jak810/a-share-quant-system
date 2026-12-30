"""Local A-share research implementations for catalogued strategy families.

These generators emit next-session EventBacktester orders from completed bars
only. They are long-only because the paper ledger does not support short sales.
They do not grant trading permission or claim live profitability.
"""
from __future__ import annotations

from collections import defaultdict
from math import sqrt
from typing import Iterable, Sequence

from .backtest import BacktestOrder, HistoricalBar
from .ledger import Side


def _group(bars: Iterable[HistoricalBar]) -> dict[str, list[HistoricalBar]]:
    grouped: dict[str, list[HistoricalBar]] = defaultdict(list)
    for bar in bars:
        if not isinstance(bar, HistoricalBar):
            raise TypeError("bars只能包含HistoricalBar")
        grouped[bar.code].append(bar)
    for code, history in grouped.items():
        history.sort(key=lambda item: item.timestamp)
        if any(history[i].timestamp == history[i + 1].timestamp for i in range(len(history) - 1)):
            raise ValueError(f"{code}存在重复交易日K线")
    return dict(grouped)


def _returns(closes: Sequence[float]) -> list[float]:
    return [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]


def _order(code: str, side: Side, bar: HistoricalBar, family: str, quantity: int = 100) -> BacktestOrder:
    return BacktestOrder(
        order_id=f"{family}-{code}-{bar.timestamp.date().isoformat()}-{side.value}",
        code=code, side=side, quantity=quantity, signal_at=bar.timestamp, source=family,
    )


def statistical_arbitrage_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, entry_z: float = 1.5,
    quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Long-only pairs residual: buy the laggard when the spread z-score is extreme."""
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("统计套利至少需要两只证券")
    codes = sorted(grouped)
    left, right = grouped[codes[0]], grouped[codes[1]]
    n = min(len(left), len(right))
    orders: list[BacktestOrder] = []
    active: str | None = None
    for index in range(lookback, n):
        spread = [
            left[i].close / left[i - lookback].close - right[i].close / right[i - lookback].close
            for i in range(index - lookback + 1, index + 1)
        ]
        mean = sum(spread) / len(spread)
        var = sum((value - mean) ** 2 for value in spread) / len(spread)
        if var <= 0:
            continue
        zscore = (spread[-1] - mean) / sqrt(var)
        signal_bar = left[index]
        if active is None and zscore <= -entry_z:
            orders.append(_order(codes[0], Side.BUY, signal_bar, "statarb", quantity))
            active = codes[0]
        elif active is None and zscore >= entry_z:
            orders.append(_order(codes[1], Side.BUY, right[index], "statarb", quantity))
            active = codes[1]
        elif active is not None and abs(zscore) < 0.25:
            history = grouped[active]
            orders.append(_order(active, Side.SELL, history[index], "statarb", quantity))
            active = None
    return tuple(orders)


def multi_factor_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Cross-sectional momentum minus volatility rank; hold the top name only."""
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("多因子截面至少需要两只证券")
    length = min(len(history) for history in grouped.values())
    orders: list[BacktestOrder] = []
    held: str | None = None
    for index in range(lookback, length):
        scores = []
        for code, history in grouped.items():
            closes = [bar.close for bar in history[:index + 1]]
            rets = _returns(closes[-lookback - 1:])
            momentum = closes[-1] / closes[-lookback - 1] - 1.0
            vol = sqrt(sum(value * value for value in rets) / len(rets)) if rets else 0.0
            scores.append((momentum - vol, code, history[index]))
        winner = max(scores, key=lambda item: (item[0], item[1]))
        if held != winner[1]:
            if held is not None:
                orders.append(_order(held, Side.SELL, grouped[held][index], "multifactor", quantity))
            orders.append(_order(winner[1], Side.BUY, winner[2], "multifactor", quantity))
            held = winner[1]
    return tuple(orders)


def market_neutral_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Long-only residual momentum versus the equal-weight universe; no short sales."""
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("市场中性残差至少需要两只证券")
    length = min(len(history) for history in grouped.values())
    orders: list[BacktestOrder] = []
    held: str | None = None
    for index in range(lookback, length):
        universe = []
        for code, history in grouped.items():
            ret = history[index].close / history[index - lookback].close - 1.0
            universe.append((ret, code, history[index]))
        market = sum(item[0] for item in universe) / len(universe)
        residual = max(universe, key=lambda item: (item[0] - market, item[1]))
        if residual[0] - market <= 0:
            if held is not None:
                orders.append(_order(held, Side.SELL, grouped[held][index], "mktneutral", quantity))
                held = None
            continue
        if held != residual[1]:
            if held is not None:
                orders.append(_order(held, Side.SELL, grouped[held][index], "mktneutral", quantity))
            orders.append(_order(residual[1], Side.BUY, residual[2], "mktneutral", quantity))
            held = residual[1]
    return tuple(orders)


def volatility_risk_premium_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Buy the lowest realized-volatility name; exit when its vol rank worsens."""
    grouped = _group(bars)
    length = min(len(history) for history in grouped.values())
    orders: list[BacktestOrder] = []
    held: str | None = None
    for index in range(lookback, length):
        ranked = []
        for code, history in grouped.items():
            rets = _returns([bar.close for bar in history[index - lookback:index + 1]])
            vol = sqrt(sum(value * value for value in rets) / len(rets))
            ranked.append((vol, code, history[index]))
        choice = min(ranked, key=lambda item: (item[0], item[1]))
        if held != choice[1]:
            if held is not None:
                orders.append(_order(held, Side.SELL, grouped[held][index], "volprem", quantity))
            orders.append(_order(choice[1], Side.BUY, choice[2], "volprem", quantity))
            held = choice[1]
    return tuple(orders)


def ml_statistical_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 10, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Walk-forward linear score of lagged returns; long when the score is positive."""
    grouped = _group(bars)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        active = False
        closes = [bar.close for bar in history]
        for index in range(lookback + 2, len(history)):
            xs = _returns(closes[index - lookback - 1:index])
            ys = _returns(closes[index - lookback:index + 1])
            if len(xs) != len(ys) or len(xs) < 3:
                continue
            mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
            var_x = sum((value - mean_x) ** 2 for value in xs)
            if var_x <= 0:
                continue
            beta = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / var_x
            score = mean_y + beta * (xs[-1] - mean_x)
            bar = history[index]
            if not active and score > 0:
                orders.append(_order(code, Side.BUY, bar, "mlstat", quantity))
                active = True
            elif active and score <= 0:
                orders.append(_order(code, Side.SELL, bar, "mlstat", quantity))
                active = False
    return tuple(orders)


def portfolio_optimization_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Inverse-volatility allocation: hold the lowest-vol names with fixed lots."""
    return volatility_risk_premium_orders(bars, lookback=lookback, quantity=quantity)


def dynamic_allocation_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Hold the universe only when equal-weight momentum is positive."""
    grouped = _group(bars)
    length = min(len(history) for history in grouped.values())
    orders: list[BacktestOrder] = []
    invested = False
    codes = sorted(grouped)
    for index in range(lookback, length):
        momentum = sum(
            grouped[code][index].close / grouped[code][index - lookback].close - 1.0
            for code in codes
        ) / len(codes)
        stamp_bar = grouped[codes[0]][index]
        if not invested and momentum > 0:
            for code in codes:
                orders.append(_order(code, Side.BUY, grouped[code][index], "dynalloc", quantity))
            invested = True
        elif invested and momentum <= 0:
            for code in codes:
                orders.append(_order(code, Side.SELL, grouped[code][index], "dynalloc", quantity))
            invested = False
        _ = stamp_bar
    return tuple(orders)


FAMILY_GENERATORS = {
    "statistical_arbitrage": statistical_arbitrage_orders,
    "multi_factor": multi_factor_orders,
    "market_neutral": market_neutral_orders,
    "volatility_risk_premium": volatility_risk_premium_orders,
    "ml_statistical": ml_statistical_orders,
    "portfolio_optimization": portfolio_optimization_orders,
    "dynamic_allocation": dynamic_allocation_orders,
}

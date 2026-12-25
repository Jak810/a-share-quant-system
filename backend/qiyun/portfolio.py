"""组合收益相关性诊断；输入必须是同频、同口径的日期收益率序列。"""
from __future__ import annotations
from dataclasses import dataclass
from math import fsum, sqrt
from typing import Mapping, Sequence


@dataclass(frozen=True)
class CorrelationPair:
    left: str
    right: str
    observations: int
    correlation: float
    warning: str | None = None


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    mx, my = fsum(xs) / len(xs), fsum(ys) / len(ys)
    dx, dy = [x - mx for x in xs], [y - my for y in ys]
    sx, sy = fsum(x*x for x in dx), fsum(y*y for y in dy)
    if sx <= 0 or sy <= 0:
        return None
    return fsum(a*b for a, b in zip(dx, dy)) / sqrt(sx * sy)


def pairwise_correlations(returns: Mapping[str, Mapping[str, float]],
                          min_observations: int = 20) -> tuple[CorrelationPair, ...]:
    """按日期键对齐收益率，缺失日期不填零；样本不足或方差为零时不输出伪相关。"""
    if min_observations < 3:
        raise ValueError("min_observations 不得小于3")
    symbols = sorted(returns)
    if len(symbols) < 2:
        return ()
    for symbol, series in returns.items():
        if not symbol or not isinstance(series, Mapping):
            raise ValueError("收益率输入格式无效")
        for date, value in series.items():
            if not isinstance(date, str) or not date:
                raise ValueError("收益率日期键必须是非空字符串")
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ValueError("收益率必须为数值")
            if number != number or number in (float("inf"), float("-inf")):
                raise ValueError("收益率必须为有限数值")
    pairs = []
    for i, left in enumerate(symbols):
        for right in symbols[i+1:]:
            dates = sorted(set(returns[left]) & set(returns[right]))
            if len(dates) < min_observations:
                continue
            xs = [float(returns[left][d]) for d in dates]
            ys = [float(returns[right][d]) for d in dates]
            corr = _pearson(xs, ys)
            if corr is None:
                continue
            corr = max(-1.0, min(1.0, corr))
            warning = "高正相关：分散化效果可能有限" if corr >= 0.8 else None
            pairs.append(CorrelationPair(left, right, len(dates), round(corr, 6), warning))
    return tuple(sorted(pairs, key=lambda p: p.correlation, reverse=True))

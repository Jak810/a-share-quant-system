"""无未来函数的K线分型确认工具；不是完整缠论实现。"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class ConfirmedPivot:
    kind: str                  # HIGH / LOW
    pivot_index: int           # 分型实际发生的K线索引
    confirmed_at: int          # 右侧K线完成后才可确认的索引
    price: float


def confirmed_pivots(bars: Sequence[dict], left: int = 1, right: int = 1) -> tuple[ConfirmedPivot, ...]:
    """识别严格局部高低点。pivot 只在 confirmed_at 时刻对策略可见。

    使用严格比较以避免相等高低点产生重复分型；不回填到 pivot_index 时刻。
    """
    if left < 1 or right < 1:
        raise ValueError("分型左右确认窗口必须至少为1")
    if len(bars) < left + right + 1:
        return ()
    highs, lows = [], []
    for row in bars:
        try:
            h, lo = float(row["high"]), float(row["low"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("K线必须包含有效 high/low")
        if lo <= 0 or h < lo:
            raise ValueError("K线 high/low 关系无效")
        highs.append(h); lows.append(lo)
    found = []
    for i in range(left, len(bars) - right):
        prev_h = highs[i-left:i]
        next_h = highs[i+1:i+right+1]
        prev_l = lows[i-left:i]
        next_l = lows[i+1:i+right+1]
        if all(highs[i] > x for x in prev_h + next_h):
            found.append(ConfirmedPivot("HIGH", i, i + right, highs[i]))
        if all(lows[i] < x for x in prev_l + next_l):
            found.append(ConfirmedPivot("LOW", i, i + right, lows[i]))
    return tuple(sorted(found, key=lambda p: (p.confirmed_at, p.pivot_index, p.kind)))

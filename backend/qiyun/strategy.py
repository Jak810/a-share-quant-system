"""迁移自旧版 qyPlanV05 的可审计策略计划层。

只计算候选价位，不发单、不读取全局状态。所有 K 线必须按时间升序，
最后一根视为当前交易日；结构窗口明确排除最后一根，避免当日未来信息污染。
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from numbers import Real
from typing import Sequence


@dataclass(frozen=True)
class EntryCandidate:
    name: str
    price: float
    kind: str                 # limit / immediate
    actionable: bool          # immediate 默认不允许自动执行
    note: str


@dataclass(frozen=True)
class StrategyPlan:
    code: str
    reference_price: float
    atr14: float
    structural_low20: float
    structural_high60: float
    stop: float
    stop_distance_pct: float
    targets: tuple[float, float, float]
    entries: tuple[EntryCandidate, ...]
    warnings: tuple[str, ...] = ()


class StrategyInputError(ValueError):
    pass


def _num(row: dict, key: str) -> float:
    try:
        raw = row[key]
        if not isinstance(raw, (Real, Decimal)) or isinstance(raw, bool):
            raise TypeError
        v = float(raw)
    except (KeyError, TypeError, ValueError, OverflowError):
        raise StrategyInputError(f"K线缺少有效字段: {key}")
    if not isfinite(v) or v <= 0:
        raise StrategyInputError(f"K线字段 {key} 必须大于0")
    return v


def _round_finite(value: float, digits: int, field: str) -> float:
    if not isfinite(value):
        raise StrategyInputError(f"{field}计算结果无效")
    try:
        rounded = round(value, digits)
    except (OverflowError, TypeError, ValueError) as exc:
        raise StrategyInputError(f"{field}计算结果无效") from exc
    if not isfinite(rounded):
        raise StrategyInputError(f"{field}计算结果无效")
    return rounded


def _atr(bars: Sequence[dict], period: int = 14) -> float:
    trs = []
    for i in range(1, len(bars)):
        h, l = _num(bars[i], "high"), _num(bars[i], "low")
        prev_c = _num(bars[i - 1], "close")
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    if len(trs) < period:
        raise StrategyInputError("计算 ATR14 的有效历史数据不足")
    return sum(trs[-period:]) / period


def build_plan(code: str, bars: Sequence[dict], price: float,
               max_stop_pct: float = 0.10) -> StrategyPlan:
    """生成旧版 V05 结构止损/三档目标/买点计划；不计算最终股数。

    至少需要 61 根有效日K，以便形成不含当日的20日与60日结构窗口。
    涨跌停、停牌、复权连续性和数据源真实性由上游数据校验层负责。
    """
    if (not isinstance(code, str) or not code.strip()
            or not isinstance(bars, Sequence) or isinstance(bars, (str, bytes))
            or len(bars) < 61):
        raise StrategyInputError("至少需要61根按时间升序排列的日K")
    if (not isinstance(price, (Real, Decimal)) or isinstance(price, bool)
            or not isinstance(max_stop_pct, (Real, Decimal)) or isinstance(max_stop_pct, bool)):
        raise StrategyInputError("现价或止损距离参数无效")
    try:
        price = float(price)
        max_stop_pct = float(max_stop_pct)
    except (TypeError, ValueError, OverflowError) as exc:
        raise StrategyInputError("现价或止损距离参数无效") from exc
    if (not isfinite(price) or not isfinite(max_stop_pct)
            or price <= 0 or not 0 < max_stop_pct <= 0.5):
        raise StrategyInputError("现价或止损距离参数无效")
    # 校验 OHLC 关系和顺序字段，阻止畸形K线进入结构计算。
    for row in bars:
        o, h, l, c = (_num(row, k) for k in ("open", "high", "low", "close"))
        if h < max(o, c, l) or l > min(o, c, h):
            raise StrategyInputError("发现 OHLC 关系异常的K线")
    last = bars[-1]
    prior = bars[:-1]             # 关键：结构窗口排除当前K线
    w20, w60 = prior[-20:], prior[-60:]
    low20 = min(_num(x, "low") for x in w20)
    high60 = max(_num(x, "high") for x in w60)
    atr = _atr(bars, 14)
    if not isfinite(atr) or atr <= 0:
        raise StrategyInputError("ATR计算结果无效")
    stop = _round_finite(min(low20, high60 * 0.975), 2, "止损价")
    if not 0 < stop < price:
        raise StrategyInputError("结构止损不低于现价，禁止形成买入计划")
    stop_pct = (price - stop) / price
    if not isfinite(stop_pct):
        raise StrategyInputError("止损距离计算结果无效")
    warnings = ()
    if stop_pct > max_stop_pct:
        warnings = (f"结构止损距离 {stop_pct:.1%} 超过 {max_stop_pct:.1%}，全部买点禁用",)

    # 目标位优先取现价上方、4ATR以内的历史阻力；不足时按ATR补齐。
    cap = 4 * atr
    if not isfinite(cap):
        raise StrategyInputError("目标位搜索区间计算结果无效")
    highs = sorted({round(_num(x, "high"), 2) for x in prior
                    if price < _num(x, "high") <= price + cap})
    base = highs[0] if highs else price + 2 * atr
    if not isfinite(base):
        raise StrategyInputError("目标价计算结果无效")
    targets_list = [base]
    while len(targets_list) < 3:
        candidate = targets_list[-1] + atr
        if not isfinite(candidate):
            raise StrategyInputError("目标价计算结果无效")
        targets_list.append(candidate)
    targets = tuple(_round_finite(x, 2, "目标价") for x in targets_list[:3])
    if not all(isfinite(value) for value in (stop, *targets)):
        raise StrategyInputError("止损或目标价计算结果无效")

    today_low = _num(last, "low")
    buy1 = _round_finite(today_low - 0.5 * atr, 2, "买点")
    buy2 = _round_finite(min(low20, high60 * 0.975) + 0.5 * atr, 2, "买点")
    if not all(isfinite(value) for value in (buy1, buy2)):
        raise StrategyInputError("买点计算结果无效")
    entries = (
        EntryCandidate("回落限价", buy1, "limit", not warnings and buy1 > stop,
                       "今日低点下方0.5×ATR；等待价格到位"),
        EntryCandidate("结构确认", buy2, "limit", not warnings and buy2 > stop,
                       "结构位上方0.5×ATR；需确认收回结构位"),
        EntryCandidate("现价观察", _round_finite(price, 2, "现价"), "immediate", False,
                       "仅展示现价，不作为自动买入指令"),
    )
    return StrategyPlan(code, _round_finite(price, 2, "现价"),
                        _round_finite(atr, 4, "ATR"),
                        _round_finite(low20, 2, "结构低点"),
                        _round_finite(high60, 2, "结构高点"),
                        stop, _round_finite(stop_pct, 6, "止损距离"), targets,
                        entries, warnings)

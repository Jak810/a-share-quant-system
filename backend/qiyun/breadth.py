"""市场宽度与行业强弱统计。只处理调用方提供的已校验快照，不联网、不补造数据。"""
from __future__ import annotations
from dataclasses import dataclass
from statistics import median
from typing import Mapping, Sequence


@dataclass(frozen=True)
class MarketBreadth:
    total_input: int
    valid_count: int
    excluded_count: int
    advancing: int
    declining: int
    unchanged: int
    advance_ratio: float | None
    median_change_pct: float | None
    limit_up: int
    limit_down: int
    total_amount: float
    top10_amount_share: float | None
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class SectorStrength:
    sector: str
    constituents: int
    advancing_ratio: float
    average_change_pct: float
    median_change_pct: float
    total_amount: float
    relative_strength_pct: float


def _finite_number(row: Mapping, key: str, *, nonnegative: bool = False) -> float:
    try:
        value = float(row[key])
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"股票快照缺少有效字段: {key}")
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"字段 {key} 不是有限数值")
    if nonnegative and value < 0:
        raise ValueError(f"字段 {key} 不得为负数")
    return value


def calculate_market_breadth(rows: Sequence[Mapping]) -> MarketBreadth:
    """输入每只股票当日涨跌幅、成交额、停牌及涨跌停标记。

    停牌样本排除在涨跌家数分母之外；不根据涨跌幅猜测涨跌停，
    limit_up/limit_down 必须由按板块及日期规则计算的上游提供。
    """
    if not rows:
        raise ValueError("市场快照为空")
    valid = []
    excluded = 0
    codes = set()
    for row in rows:
        code = str(row.get("code", "")).strip()
        if not code:
            raise ValueError("股票快照缺少证券代码")
        if code in codes:
            raise ValueError(f"市场快照存在重复证券: {code}")
        codes.add(code)
        suspended = row.get("suspended", False)
        if not isinstance(suspended, bool):
            raise ValueError("suspended 必须为布尔值")
        if suspended:
            excluded += 1
            continue
        change = _finite_number(row, "change_pct")
        amount = _finite_number(row, "amount", nonnegative=True)
        limit_up, limit_down = row.get("limit_up", False), row.get("limit_down", False)
        if not isinstance(limit_up, bool) or not isinstance(limit_down, bool):
            raise ValueError("涨跌停标记必须为布尔值")
        if limit_up and limit_down:
            raise ValueError("同一证券不能同时标记涨停和跌停")
        valid.append((code, change, amount, limit_up, limit_down))
    if not valid:
        raise ValueError("有效交易样本为空")
    advancing = sum(x[1] > 0 for x in valid)
    declining = sum(x[1] < 0 for x in valid)
    unchanged = len(valid) - advancing - declining
    amounts = sorted((x[2] for x in valid), reverse=True)
    total_amount = sum(amounts)
    warnings = []
    if len(valid) < 100:
        warnings.append("有效样本少于100只；不能代表全市场宽度")
    if excluded:
        warnings.append(f"已排除{excluded}只停牌证券")
    if total_amount <= 0:
        warnings.append("成交额总和为零，无法计算成交额集中度")
    return MarketBreadth(
        total_input=len(rows), valid_count=len(valid), excluded_count=excluded,
        advancing=advancing, declining=declining, unchanged=unchanged,
        advance_ratio=round(advancing / len(valid), 6),
        median_change_pct=round(median(x[1] for x in valid), 6),
        limit_up=sum(x[3] for x in valid), limit_down=sum(x[4] for x in valid),
        total_amount=round(total_amount, 2),
        top10_amount_share=round(sum(amounts[:10]) / total_amount, 6) if total_amount > 0 else None,
        warnings=tuple(warnings),
    )


def rank_sector_strength(rows: Sequence[Mapping], code_to_sector: Mapping[str, str],
                         market_average_change_pct: float = 0.0,
                         min_constituents: int = 3) -> tuple[SectorStrength, ...]:
    """按行业成分股等权涨跌幅、上涨比例和成交额排序；不是资金净流入推断。"""
    if min_constituents < 1:
        raise ValueError("min_constituents 必须至少为1")
    if not rows:
        raise ValueError("行业快照为空")
    groups: dict[str, list[tuple[float, float]]] = {}
    seen = set()
    for row in rows:
        code = str(row.get("code", "")).strip()
        if not code or code in seen:
            raise ValueError("行业快照证券代码缺失或重复")
        seen.add(code)
        sector = str(code_to_sector.get(code, "")).strip()
        if not sector:
            continue
        if row.get("suspended", False):
            continue
        change = _finite_number(row, "change_pct")
        amount = _finite_number(row, "amount", nonnegative=True)
        groups.setdefault(sector, []).append((change, amount))
    result = []
    for sector, values in groups.items():
        if len(values) < min_constituents:
            continue
        changes = [x[0] for x in values]
        avg = sum(changes) / len(changes)
        result.append(SectorStrength(
            sector=sector, constituents=len(values),
            advancing_ratio=round(sum(x > 0 for x in changes) / len(changes), 6),
            average_change_pct=round(avg, 6), median_change_pct=round(median(changes), 6),
            total_amount=round(sum(x[1] for x in values), 2),
            relative_strength_pct=round(avg - market_average_change_pct, 6),
        ))
    return tuple(sorted(result, key=lambda x: (x.relative_strength_pct, x.advancing_ratio,
                                                x.total_amount), reverse=True))

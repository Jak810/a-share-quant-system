"""Fail-closed ETF look-through and independent exposure/concentration ledgers.

Loss-risk budget is deliberately excluded: it remains owned by risk_budget.RiskBudgetLedger.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from typing import Mapping, Sequence


def _decimal(value: object, field: str, *, positive: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field}必须是有限数值")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field}必须是有限数值") from None
    if not result.is_finite() or result < 0 or (positive and result == 0):
        raise ValueError(f"{field}必须是有限{'正' if positive else '非负'}数值")
    return result


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128:
        raise ValueError(f"{field}不能为空且长度不得超过128")
    return value.strip()


@dataclass(frozen=True)
class Holding:
    code: str
    asset_type: str
    market_value: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "证券代码"))
        if self.asset_type not in {"STOCK", "ETF"}:
            raise ValueError("持仓资产类型仅支持STOCK/ETF")
        object.__setattr__(self, "market_value", _decimal(self.market_value, "持仓市值", positive=True))


@dataclass(frozen=True)
class Component:
    code: str
    weight: Decimal
    sector: str | None
    themes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "成分证券代码"))
        weight = _decimal(self.weight, "成分权重")
        if weight > 1:
            raise ValueError("单项ETF成分权重不得超过100%")
        object.__setattr__(self, "weight", weight)
        if self.sector is not None:
            object.__setattr__(self, "sector", _text(self.sector, "行业分类"))
        if not isinstance(self.themes, (tuple, list)):
            raise ValueError("主题必须为序列")
        clean = tuple(sorted({_text(x, "主题") for x in self.themes}))
        object.__setattr__(self, "themes", clean)


@dataclass(frozen=True)
class ETFComponentSnapshot:
    etf_code: str
    as_of: date
    source: str
    version: str
    components: tuple[Component, ...]
    reported_coverage: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "etf_code", _text(self.etf_code, "ETF代码"))
        if not isinstance(self.as_of, date) or isinstance(self.as_of, datetime):
            raise ValueError("ETF成分基准日期无效")
        object.__setattr__(self, "source", _text(self.source, "成分数据来源"))
        object.__setattr__(self, "version", _text(self.version, "成分数据版本"))
        if not isinstance(self.components, (tuple, list)) or not self.components:
            raise ValueError("ETF成分不能为空")
        if any(not isinstance(x, Component) for x in self.components):
            raise ValueError("ETF成分对象类型无效")
        object.__setattr__(self, "components", tuple(self.components))
        coverage = _decimal(self.reported_coverage, "成分覆盖率")
        if coverage > 1:
            raise ValueError("成分覆盖率不得超过100%")
        object.__setattr__(self, "reported_coverage", coverage)


@dataclass(frozen=True)
class ExposureRow:
    key: str
    market_value: Decimal
    weight: Decimal


@dataclass(frozen=True)
class MarketValueExposureLedger:
    total_market_value: Decimal
    rows: tuple[ExposureRow, ...]
    source_digest: str


@dataclass(frozen=True)
class ConcentrationLedger:
    by_sector: tuple[ExposureRow, ...]
    by_theme: tuple[ExposureRow, ...]
    unknown_sector_codes: tuple[str, ...]
    unknown_theme_codes: tuple[str, ...]
    complete: bool


@dataclass(frozen=True)
class ExposureSnapshot:
    valid: bool
    market_value: MarketValueExposureLedger | None
    concentration: ConcentrationLedger | None
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    as_of: date


def build_exposure_snapshot(
    holdings: Sequence[Holding],
    etf_components: Mapping[str, ETFComponentSnapshot],
    *,
    security_metadata: Mapping[str, Component] | None = None,
    as_of: date,
    max_component_age_days: int = 7,
    min_coverage: Decimal = Decimal("0.98"),
    weight_tolerance: Decimal = Decimal("0.0001"),
) -> ExposureSnapshot:
    """Build bottom-up market-value and concentration books; unknown ETF exposure blocks."""
    blockers: list[str] = []
    warnings: list[str] = []
    if not isinstance(as_of, date) or isinstance(as_of, datetime) or isinstance(max_component_age_days, bool) or not isinstance(max_component_age_days, int) or max_component_age_days < 0:
        raise ValueError("评估日期或成分最大时效参数无效")
    min_cov = _decimal(min_coverage, "最低覆盖率")
    tolerance = _decimal(weight_tolerance, "权重容差")
    if min_cov <= 0 or min_cov > 1 or tolerance > Decimal("0.01"):
        raise ValueError("覆盖率或权重容差参数无效")
    if not isinstance(holdings, (tuple, list)) or any(not isinstance(x, Holding) for x in holdings):
        raise ValueError("持仓必须为Holding序列")
    if len({x.code for x in holdings}) != len(holdings):
        raise ValueError("同一证券出现重复持仓记录，必须先合并")
    if not isinstance(etf_components, Mapping):
        raise ValueError("ETF成分数据必须为映射")
    if security_metadata is None:
        security_metadata = {}
    if not isinstance(security_metadata, Mapping):
        raise ValueError("证券分类元数据必须为映射")

    underlying_values: dict[str, Decimal] = {}
    sector_values: dict[str, Decimal] = {}
    theme_values: dict[str, Decimal] = {}
    unknown_sector: set[str] = set()
    unknown_theme: set[str] = set()
    canonical_metadata: dict[str, tuple[str | None, tuple[str, ...]]] = {}
    total = sum((h.market_value for h in holdings), Decimal("0"))
    digest_rows: list[dict] = []
    if not holdings:
        digest = sha256(b"[]").hexdigest()
        return ExposureSnapshot(True, MarketValueExposureLedger(Decimal("0"), (), digest),
            ConcentrationLedger((), (), (), (), True), (), (), as_of)

    def add_component(code: str, value: Decimal, sector: str | None, themes: tuple[str, ...]) -> None:
        metadata = (sector, tuple(sorted(themes)))
        prior = canonical_metadata.get(code)
        if prior is not None and prior != metadata:
            blockers.append(f"底层证券{code}在直接持仓/ETF成分或不同ETF之间的行业主题分类冲突")
            return
        canonical_metadata[code] = metadata
        underlying_values[code] = underlying_values.get(code, Decimal("0")) + value
        if sector is None:
            unknown_sector.add(code)
        else:
            sector_values[sector] = sector_values.get(sector, Decimal("0")) + value
        if not themes:
            unknown_theme.add(code)
        for theme in themes:
            theme_values[theme] = theme_values.get(theme, Decimal("0")) + value

    for holding in holdings:
        if holding.asset_type == "STOCK":
            component = security_metadata.get(holding.code)
            if component is None or not isinstance(component, Component) or component.code != holding.code:
                blockers.append(f"股票{holding.code}缺少可信行业/主题元数据")
                continue
            add_component(holding.code, holding.market_value, component.sector, component.themes)
            digest_rows.append({"holding": holding.code, "value": str(holding.market_value),
                                "sector": component.sector, "themes": component.themes})
            continue

        snapshot = etf_components.get(holding.code)
        if snapshot is None:
            blockers.append(f"ETF{holding.code}缺少成分穿透数据，未知暴露不得视为零")
            continue
        if snapshot.etf_code != holding.code:
            blockers.append(f"ETF{holding.code}成分数据证券代码不匹配")
            continue
        age = (as_of - snapshot.as_of).days
        if age < 0 or age > max_component_age_days:
            blockers.append(f"ETF{holding.code}成分数据过期或日期异常：{age}天")
            continue
        weights = sum((x.weight for x in snapshot.components), Decimal("0"))
        if snapshot.reported_coverage < min_cov:
            blockers.append(f"ETF{holding.code}成分覆盖率不足：{snapshot.reported_coverage}")
            continue
        if abs(weights - Decimal("1")) > tolerance:
            blockers.append(f"ETF{holding.code}成分权重合计不等于100%：{weights}")
            continue
        for component in snapshot.components:
            add_component(component.code, holding.market_value * component.weight,
                          component.sector, component.themes)
        digest_rows.append({"holding": holding.code, "value": str(holding.market_value),
                            "source": snapshot.source, "as_of": snapshot.as_of.isoformat(),
                            "version": snapshot.version, "coverage": str(snapshot.reported_coverage),
                            "components": [(x.code, str(x.weight), x.sector, x.themes) for x in snapshot.components]})

    if blockers:
        return ExposureSnapshot(False, None, None, tuple(blockers), tuple(warnings), as_of)
    if total <= 0:
        return ExposureSnapshot(False, None, None, ("组合持仓总市值必须为正数",), (), as_of)

    def rows(values: Mapping[str, Decimal]) -> tuple[ExposureRow, ...]:
        return tuple(ExposureRow(k, v, v / total) for k, v in sorted(values.items(), key=lambda item: (-item[1], item[0])))

    concentration = ConcentrationLedger(rows(sector_values), rows(theme_values),
                                        tuple(sorted(unknown_sector)), tuple(sorted(unknown_theme)),
                                        not unknown_sector and not unknown_theme)
    if unknown_sector:
        warnings.append("部分底层资产缺少行业分类，行业集中度不完整")
    if unknown_theme:
        warnings.append("部分底层资产缺少主题分类，主题集中度不完整")
    digest = sha256(json.dumps(digest_rows, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    market = MarketValueExposureLedger(total, rows(underlying_values), digest)
    return ExposureSnapshot(True, market, concentration, (), tuple(warnings), as_of)

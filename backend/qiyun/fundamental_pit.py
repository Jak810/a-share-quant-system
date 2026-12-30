"""Point-in-time fundamental and capital-flow records.

A figure is usable only after its announcement is available. Report-period end
dates are not availability dates. Licensed statement vendors stay blocked.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
from typing import Any, Callable, Mapping, Sequence

from .algorithm_library import CapitalFlowSnapshot, FundamentalSnapshot
from .market_store import ProviderTransportError


STATUS_BLOCKED_ON_DATA = "blocked_on_data"
STATUS_BLOCKED_LICENSE = "blocked_license"


def _aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}必须带时区")
    return value


def _finite_or_none(value: object, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(float(value)):
        raise ValueError(f"{name}必须为有限数字或空")
    return float(value)


@dataclass(frozen=True)
class FundamentalRecord:
    code: str
    report_period_end: date
    announcement_date: date
    available_at: datetime
    source: str
    earnings_yield: float | None = None
    book_to_price: float | None = None
    roe: float | None = None
    leverage: float | None = None
    earnings_growth: float | None = None
    revenue_growth: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("基本面证券代码无效")
        if type(self.report_period_end) is not date or type(self.announcement_date) is not date:
            raise ValueError("报告期和公告日必须为date")
        if self.announcement_date < self.report_period_end:
            raise ValueError("公告日不能早于报告期末")
        stamp = _aware(self.available_at, "available_at")
        if stamp.date() < self.announcement_date:
            raise ValueError("可用时间不能早于公告日")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("基本面来源不能为空")
        for name in (
            "earnings_yield", "book_to_price", "roe", "leverage",
            "earnings_growth", "revenue_growth",
        ):
            object.__setattr__(self, name, _finite_or_none(getattr(self, name), name))


@dataclass(frozen=True)
class CapitalFlowRecord:
    code: str
    session_date: date
    available_at: datetime
    net_inflow: float
    turnover: float
    source: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("资金流证券代码无效")
        if type(self.session_date) is not date:
            raise ValueError("资金流交易日必须为date")
        stamp = _aware(self.available_at, "available_at")
        if stamp.date() < self.session_date:
            raise ValueError("资金流可用时间不能早于交易日")
        if isinstance(self.net_inflow, bool) or not isfinite(float(self.net_inflow)):
            raise ValueError("净流入必须为有限数字")
        if isinstance(self.turnover, bool) or not isfinite(float(self.turnover)) or float(self.turnover) < 0:
            raise ValueError("成交额必须为有限非负数")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("资金流来源不能为空")


class PointInTimeFundamentalStore:
    def __init__(self) -> None:
        self._fundamentals: list[FundamentalRecord] = []
        self._flows: list[CapitalFlowRecord] = []

    def add_fundamental(self, record: FundamentalRecord) -> None:
        if not isinstance(record, FundamentalRecord):
            raise TypeError("必须写入FundamentalRecord")
        self._fundamentals.append(record)

    def add_capital_flow(self, record: CapitalFlowRecord) -> None:
        if not isinstance(record, CapitalFlowRecord):
            raise TypeError("必须写入CapitalFlowRecord")
        self._flows.append(record)

    def fundamentals_as_of(self, as_of: datetime) -> dict[str, FundamentalSnapshot]:
        stamp = _aware(as_of, "as_of")
        latest: dict[str, FundamentalRecord] = {}
        for record in self._fundamentals:
            if record.available_at > stamp:
                continue
            previous = latest.get(record.code)
            if previous is None or (
                record.report_period_end, record.available_at
            ) > (previous.report_period_end, previous.available_at):
                latest[record.code] = record
        return {
            code: FundamentalSnapshot(
                code, item.earnings_yield, item.book_to_price, item.roe,
                item.leverage, item.earnings_growth, item.revenue_growth,
            )
            for code, item in latest.items()
        }

    def capital_flow_as_of(self, as_of: datetime) -> dict[str, CapitalFlowSnapshot]:
        stamp = _aware(as_of, "as_of")
        latest: dict[str, CapitalFlowRecord] = {}
        for record in self._flows:
            if record.available_at > stamp:
                continue
            previous = latest.get(record.code)
            if previous is None or (record.session_date, record.available_at) > (
                previous.session_date, previous.available_at
            ):
                latest[record.code] = record
        return {
            code: CapitalFlowSnapshot(code, item.net_inflow, item.turnover)
            for code, item in latest.items()
        }


class LicensedFundamentalVendor:
    vendor_id = "licensed_fundamentals"
    status = STATUS_BLOCKED_LICENSE

    def fetch_statements(self, codes: Sequence[str]):
        raise PermissionError("持牌财务报表供应商未授权，禁止采集或抓取替代")

    def fetch_capital_flow(self, codes: Sequence[str]):
        raise PermissionError("持牌资金流供应商未授权，禁止采集或抓取替代")


class AkShareFundamentalAdapter:
    """Optional public AkShare statement adapter. Missing methods fail closed.

    Returned rows still require an explicit availability timestamp. The adapter
    does not treat the report-period end as the announcement time.
    """

    provider_id = "akshare_stock_financial_abstract"
    status = STATUS_BLOCKED_ON_DATA

    def __init__(
        self,
        akshare_module: Any | None = None,
        availability_resolver: Callable[[str, date], datetime] | None = None,
    ):
        if not callable(availability_resolver):
            raise ValueError("基本面必须提供公告可用时间解析器，禁止把报告期当作可用日")
        if akshare_module is None:
            try:
                import akshare as akshare_module  # type: ignore[no-redef]
            except ImportError as exc:
                raise RuntimeError("未安装AkShare；请安装项目的market-data可选依赖") from exc
        if not callable(getattr(akshare_module, "stock_financial_abstract", None)):
            raise TypeError("AkShare兼容模块必须提供可调用stock_financial_abstract")
        self._ak = akshare_module
        self._available = availability_resolver

    def fetch_records(self, code: str) -> tuple[FundamentalRecord, ...]:
        try:
            frame = self._ak.stock_financial_abstract(symbol=code)
        except Exception as exc:
            raise ProviderTransportError("AkShare基本面请求失败:" + type(exc).__name__) from exc
        if frame is None or not callable(getattr(frame, "iterrows", None)):
            raise ValueError("供应商未返回财务报表")
        records = []
        for _, row in frame.iterrows():
            period = date.fromisoformat(str(row["报告期"])[:10])
            announced = date.fromisoformat(str(row["公告日期"])[:10])
            available = self._available(code, announced)
            records.append(FundamentalRecord(
                code=code,
                report_period_end=period,
                announcement_date=announced,
                available_at=available,
                source=self.provider_id,
                earnings_yield=_optional_float(row, "盈利收益率"),
                book_to_price=_optional_float(row, "账面市值比"),
                roe=_optional_float(row, "净资产收益率"),
                leverage=_optional_float(row, "资产负债率"),
                earnings_growth=_optional_float(row, "净利润增长率"),
                revenue_growth=_optional_float(row, "营业收入增长率"),
            ))
        if not records:
            raise ValueError("财务报表为空")
        return tuple(records)


class AkShareCapitalFlowAdapter:
    provider_id = "akshare_stock_individual_fund_flow"
    status = STATUS_BLOCKED_ON_DATA

    def __init__(
        self,
        akshare_module: Any | None = None,
        availability_resolver: Callable[[str, date], datetime] | None = None,
    ):
        if not callable(availability_resolver):
            raise ValueError("资金流必须提供可用时间解析器")
        if akshare_module is None:
            try:
                import akshare as akshare_module  # type: ignore[no-redef]
            except ImportError as exc:
                raise RuntimeError("未安装AkShare；请安装项目的market-data可选依赖") from exc
        if not callable(getattr(akshare_module, "stock_individual_fund_flow", None)):
            raise TypeError("AkShare兼容模块必须提供可调用stock_individual_fund_flow")
        self._ak = akshare_module
        self._available = availability_resolver

    def fetch_records(self, code: str) -> tuple[CapitalFlowRecord, ...]:
        try:
            frame = self._ak.stock_individual_fund_flow(stock=code)
        except Exception as exc:
            raise ProviderTransportError("AkShare资金流请求失败:" + type(exc).__name__) from exc
        if frame is None or not callable(getattr(frame, "iterrows", None)):
            raise ValueError("供应商未返回资金流")
        records = []
        for _, row in frame.iterrows():
            day = date.fromisoformat(str(row["日期"])[:10])
            records.append(CapitalFlowRecord(
                code=code,
                session_date=day,
                available_at=self._available(code, day),
                net_inflow=float(row["主力净流入"]),
                turnover=float(row["成交额"]),
                source=self.provider_id,
            ))
        if not records:
            raise ValueError("资金流为空")
        return tuple(records)


def _optional_float(row: Mapping, key: str) -> float | None:
    if key not in row or row[key] is None or row[key] == "":
        return None
    return float(row[key])

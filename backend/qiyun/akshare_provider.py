"""Optional AkShare daily-bar adapter.

The adapter deliberately requires an explicit market-rule flag resolver. AkShare's
historical OHLCV endpoint does not provide reliable historical suspension/limit
state for every board and special-treatment regime; this module never guesses it.
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

from .data_ingest import OHLCVBar
from .market_store import BarRequest, ProviderTransportError

SHANGHAI = ZoneInfo("Asia/Shanghai")


class AkShareDailyProvider:
    """Fetch normalized daily bars through an injected AkShare-compatible module.

    `flags_resolver(code, session_date)` must return explicit booleans for
    suspended, limit_up and limit_down. It must use a trusted historical source.
    Volume returned by stock_zh_a_hist_em is in lots (手), converted to shares.
    """

    provider_id = "akshare_stock_zh_a_hist_em"

    def __init__(self, akshare_module: Any | None = None,
                 flags_resolver: Callable[[str, date], Mapping[str, bool]] | None = None):
        if not callable(flags_resolver):
            raise ValueError("必须提供可调用的可信历史停牌/涨跌停状态解析器；禁止猜测交易规则")
        if akshare_module is None:
            try:
                import akshare as akshare_module  # type: ignore[no-redef]
            except ImportError as exc:
                raise RuntimeError("未安装AkShare；请安装项目的market-data可选依赖") from exc
        if not callable(getattr(akshare_module, "stock_zh_a_hist_em", None)):
            raise TypeError("AkShare兼容模块必须提供可调用stock_zh_a_hist_em")
        self._ak = akshare_module
        self._flags = flags_resolver

    @staticmethod
    def _value(row: Any, key: str) -> float:
        value = row[key]
        if value is None or isinstance(value, bool):
            raise ValueError(f"行情字段{key}为空或类型无效")
        result = float(value)
        if result != result or result in (float("inf"), float("-inf")):
            raise ValueError(f"行情字段{key}不是有限数字")
        return result

    @staticmethod
    def _adjustment(basis: str) -> str:
        mapping = {"raw": "", "forward": "qfq", "backward": "hfq"}
        try:
            return mapping[basis]
        except KeyError as exc:
            raise ValueError("复权口径仅允许raw/forward/backward") from exc

    def fetch_bars(self, request: BarRequest) -> Sequence[OHLCVBar]:
        if not isinstance(request, BarRequest):
            raise TypeError("request必须为BarRequest")
        adjust = self._adjustment(request.adjustment_basis)
        output: list[OHLCVBar] = []
        for code in request.codes:
            try:
                frame = self._ak.stock_zh_a_hist_em(
                    symbol=code,
                    period="daily",
                    start_date=request.start.strftime("%Y%m%d"),
                    end_date=request.end.strftime("%Y%m%d"),
                    adjust=adjust,
                )
            except Exception as exc:
                raise ProviderTransportError(
                    "AkShare请求失败:" + type(exc).__name__
                ) from exc
            if frame is None:
                raise ValueError(f"供应商未返回{code}行情")
            iterrows = getattr(frame, "iterrows", None)
            if not callable(iterrows):
                raise TypeError("AkShare日线结果必须提供iterrows接口")
            # Pandas DataFrame is intentionally consumed by its public row interface.
            for _, row in iterrows():
                day = date.fromisoformat(str(row["日期"])[:10])
                if not request.start <= day <= request.end:
                    raise ValueError(f"供应商返回请求日期范围外数据: {code} {day}")
                flags = self._flags(code, day)
                required_flags = {"suspended", "limit_up", "limit_down"}
                if set(flags) != required_flags or any(type(flags[k]) is not bool for k in required_flags):
                    raise ValueError(f"{code} {day} 缺少明确的历史停牌/涨跌停状态")
                # AkShare daily volume is in lots (手); normalize to shares.
                volume_shares = self._value(row, "成交量") * 100.0
                output.append(OHLCVBar(
                    code=code,
                    timestamp=datetime.combine(day, time(15, 0), SHANGHAI),
                    open=self._value(row, "开盘"),
                    high=self._value(row, "最高"),
                    low=self._value(row, "最低"),
                    close=self._value(row, "收盘"),
                    volume=volume_shares,
                    amount=self._value(row, "成交额"),
                    source=self.provider_id,
                    adjustment_basis=request.adjustment_basis,
                    suspended=flags["suspended"],
                    limit_up=flags["limit_up"],
                    limit_down=flags["limit_down"],
                ))
        output.sort(key=lambda bar: (bar.timestamp, bar.code))
        seen: set[tuple[str, datetime]] = set()
        for bar in output:
            key = (bar.code, bar.timestamp)
            if key in seen:
                raise ValueError(f"供应商返回重复日线: {bar.code} {bar.timestamp.date()}")
            seen.add(key)
        return tuple(output)


def _load_akshare(akshare_module: Any | None) -> Any:
    if akshare_module is None:
        try:
            import akshare as akshare_module  # type: ignore[no-redef]
        except ImportError as exc:
            raise RuntimeError("未安装AkShare；请安装项目的market-data可选依赖") from exc
    return akshare_module


class AkShareCalendarProvider:
    """Public AkShare trade-date list. This is not an official exchange calendar."""

    provider_id = "akshare_tool_trade_date_hist_sina"
    official = False
    status = "approximation"

    def __init__(self, akshare_module: Any | None = None):
        module = _load_akshare(akshare_module)
        if not callable(getattr(module, "tool_trade_date_hist_sina", None)):
            raise TypeError("AkShare兼容模块必须提供可调用tool_trade_date_hist_sina")
        self._ak = module

    def fetch_open_dates(self, start: date, end: date) -> tuple[date, ...]:
        if type(start) is not date or type(end) is not date or end < start:
            raise ValueError("交易日历请求日期无效")
        try:
            frame = self._ak.tool_trade_date_hist_sina()
        except Exception as exc:
            raise ProviderTransportError("AkShare交易日历请求失败:" + type(exc).__name__) from exc
        iterrows = getattr(frame, "iterrows", None)
        if not callable(iterrows):
            raise TypeError("AkShare交易日历结果必须提供iterrows接口")
        opens = []
        for _, row in iterrows():
            raw = row["trade_date"] if "trade_date" in row else row["日期"]
            day = date.fromisoformat(str(raw)[:10])
            if start <= day <= end:
                opens.append(day)
        if not opens:
            raise ValueError("AkShare未返回请求区间内的开市日，禁止用工作日补齐")
        if len(set(opens)) != len(opens):
            raise ValueError("AkShare交易日历包含重复日期")
        return tuple(sorted(opens))


class AkShareEtfDailyProvider:
    """ETF daily bars via fund_etf_hist_em. Flags still require a trusted resolver."""

    provider_id = "akshare_fund_etf_hist_em"

    def __init__(self, akshare_module: Any | None = None,
                 flags_resolver: Callable[[str, date], Mapping[str, bool]] | None = None):
        if not callable(flags_resolver):
            raise ValueError("必须提供可调用的可信历史停牌/涨跌停状态解析器；禁止猜测交易规则")
        module = _load_akshare(akshare_module)
        if not callable(getattr(module, "fund_etf_hist_em", None)):
            raise TypeError("AkShare兼容模块必须提供可调用fund_etf_hist_em")
        self._ak = module
        self._flags = flags_resolver

    def fetch_bars(self, request: BarRequest) -> Sequence[OHLCVBar]:
        if not isinstance(request, BarRequest):
            raise TypeError("request必须为BarRequest")
        adjust = AkShareDailyProvider._adjustment(request.adjustment_basis)
        output: list[OHLCVBar] = []
        for code in request.codes:
            try:
                frame = self._ak.fund_etf_hist_em(
                    symbol=code, period="daily",
                    start_date=request.start.strftime("%Y%m%d"),
                    end_date=request.end.strftime("%Y%m%d"),
                    adjust=adjust,
                )
            except Exception as exc:
                raise ProviderTransportError("AkShare ETF请求失败:" + type(exc).__name__) from exc
            if frame is None or not callable(getattr(frame, "iterrows", None)):
                raise ValueError(f"供应商未返回{code} ETF行情")
            for _, row in iterrows_rows(frame):
                day = date.fromisoformat(str(row["日期"])[:10])
                if not request.start <= day <= request.end:
                    raise ValueError(f"供应商返回请求日期范围外数据: {code} {day}")
                flags = self._flags(code, day)
                required_flags = {"suspended", "limit_up", "limit_down"}
                if set(flags) != required_flags or any(type(flags[k]) is not bool for k in required_flags):
                    raise ValueError(f"{code} {day} 缺少明确的历史停牌/涨跌停状态")
                output.append(OHLCVBar(
                    code=code,
                    timestamp=datetime.combine(day, time(15, 0), SHANGHAI),
                    open=AkShareDailyProvider._value(row, "开盘"),
                    high=AkShareDailyProvider._value(row, "最高"),
                    low=AkShareDailyProvider._value(row, "最低"),
                    close=AkShareDailyProvider._value(row, "收盘"),
                    volume=AkShareDailyProvider._value(row, "成交量") * 100.0,
                    amount=AkShareDailyProvider._value(row, "成交额"),
                    source=self.provider_id,
                    adjustment_basis=request.adjustment_basis,
                    suspended=flags["suspended"],
                    limit_up=flags["limit_up"],
                    limit_down=flags["limit_down"],
                ))
        if not output:
            raise ValueError("供应商未返回ETF行情")
        output.sort(key=lambda bar: (bar.timestamp, bar.code))
        return tuple(output)


def iterrows_rows(frame: Any):
    return frame.iterrows()


class AkShareSecurityNameProvider:
    """A-share code/name list only. Exchange, board, listing date and ST need a resolver."""

    provider_id = "akshare_stock_info_a_code_name"
    status = "blocked_on_data"

    def __init__(self, akshare_module: Any | None = None,
                 master_resolver: Callable[[str, str], Mapping[str, Any]] | None = None):
        if not callable(master_resolver):
            raise ValueError("证券主数据必须提供交易所、板块、上市日期和ST状态解析器")
        module = _load_akshare(akshare_module)
        if not callable(getattr(module, "stock_info_a_code_name", None)):
            raise TypeError("AkShare兼容模块必须提供可调用stock_info_a_code_name")
        self._ak = module
        self._resolver = master_resolver

    def fetch_names(self) -> tuple[tuple[str, str], ...]:
        try:
            frame = self._ak.stock_info_a_code_name()
        except Exception as exc:
            raise ProviderTransportError("AkShare证券列表请求失败:" + type(exc).__name__) from exc
        if frame is None or not callable(getattr(frame, "iterrows", None)):
            raise ValueError("供应商未返回证券列表")
        rows = []
        for _, row in frame.iterrows():
            code = str(row["code"]).strip()
            name = str(row["name"]).strip()
            if not code or not name:
                raise ValueError("证券列表包含空代码或名称")
            rows.append((code, name))
        if not rows:
            raise ValueError("证券列表为空")
        return tuple(rows)

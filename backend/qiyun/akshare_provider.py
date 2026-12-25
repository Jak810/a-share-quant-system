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

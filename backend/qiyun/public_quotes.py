"""Public quote and historical adapters with injected transports.

Tests never call the network. Tencent, Sina and Eastmoney-style endpoints are
public quote pages, not licensed mainland feeds. Tushare and BaoStock need
their own credentials or packages and stay blocked until those are supplied.
Overseas fetch success is not evidence of mainland availability.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping, Sequence


LICENSE_NOTES = {
    "tencent_public_quote": "Public quote endpoint; redistribution and SLA are not licensed here.",
    "sina_public_quote": "Public quote endpoint; redistribution and SLA are not licensed here.",
    "eastmoney_public_quote": "Public quote endpoint; redistribution and SLA are not licensed here.",
    "tushare_historical": "Requires a Tushare token and that vendor's terms; blocked without a token.",
    "baostock_historical": "Requires the BaoStock package and its terms; blocked without the package.",
}


@dataclass(frozen=True)
class QuoteTick:
    code: str
    price: float
    exchange_timestamp: datetime
    received_timestamp: datetime
    source: str
    simulated: bool = False

    def __post_init__(self) -> None:
        for stamp in (self.exchange_timestamp, self.received_timestamp):
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                raise ValueError("行情时间戳必须带时区")
        if self.price <= 0:
            raise ValueError("行情价格必须为正")
        if not self.code or not self.source:
            raise ValueError("行情代码和来源不能为空")


class PublicQuoteAdapter:
    def __init__(self, source: str, fetcher: Callable[[str], Mapping] | None):
        if source not in LICENSE_NOTES:
            raise ValueError("未知行情来源")
        if fetcher is None:
            raise RuntimeError(f"{source}未注入传输层，测试和离线运行禁止访问网络")
        self.source = source
        self.fetcher = fetcher
        self.license_note = LICENSE_NOTES[source]

    def fetch(self, code: str, received_at: datetime) -> QuoteTick:
        payload = self.fetcher(code)
        exchange_ts = payload["exchange_timestamp"]
        if isinstance(exchange_ts, str):
            exchange_ts = datetime.fromisoformat(exchange_ts)
        return QuoteTick(code, float(payload["price"]), exchange_ts, received_at, self.source)


class BlockedHistoricalVendor:
    def __init__(self, source: str):
        if source not in {"tushare_historical", "baostock_historical"}:
            raise ValueError("未知历史数据供应商")
        self.source = source
        self.status = "blocked"
        self.license_note = LICENSE_NOTES[source]

    def fetch_bars(self, code: str):
        raise PermissionError(f"{self.source}不可用: {self.license_note}")


def failover_quote(adapters: Sequence[PublicQuoteAdapter], code: str, received_at: datetime) -> QuoteTick:
    errors = []
    for adapter in adapters:
        try:
            return adapter.fetch(code, received_at)
        except Exception as exc:
            errors.append(f"{adapter.source}:{type(exc).__name__}")
    raise RuntimeError("全部行情源失败:" + ",".join(errors))


def detect_quote_defects(
    ticks: Sequence[QuoteTick], *, now: datetime, stale_after: timedelta, expected_codes: Sequence[str],
) -> dict[str, tuple[str, ...]]:
    if now.tzinfo is None:
        raise ValueError("检测时点必须带时区")
    seen: dict[tuple[str, str], int] = {}
    stale, duplicate = [], []
    for tick in ticks:
        key = (tick.code, tick.exchange_timestamp.isoformat())
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            duplicate.append(tick.code)
        if now - tick.received_timestamp > stale_after:
            stale.append(tick.code)
        if tick.exchange_timestamp > tick.received_timestamp + timedelta(seconds=5):
            stale.append(tick.code)
    present = {tick.code for tick in ticks}
    missing = tuple(code for code in expected_codes if code not in present)
    return {
        "stale": tuple(dict.fromkeys(stale)),
        "duplicate": tuple(dict.fromkeys(duplicate)),
        "missing": missing,
    }

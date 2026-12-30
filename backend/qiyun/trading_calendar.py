"""Trading-calendar ingest and coverage checks.

Open sessions must come from an explicit source. Weekdays and natural-day gaps
are never treated as a calendar. Official SSE/SZSE/BSE holiday files remain
blocked_on_data until a verified official feed is configured.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
import json

from .market_store import SQLiteMarketStore


OFFICIAL_CALENDAR_STATUS = "blocked_on_data"
AKSHARE_CALENDAR_STATUS = "approximation"


@dataclass(frozen=True)
class CalendarIngestReport:
    exchange: str
    source: str
    start: date
    end: date
    open_days: int
    closed_days: int
    inserted: int
    batch_sha256: str
    official: bool
    status: str


def calendar_rows_from_open_dates(
    start: date, end: date, open_dates: tuple[date, ...] | list[date],
) -> tuple[tuple[date, bool], ...]:
    """Expand an explicit open-date list across every natural day in range.

    Days absent from the source list are recorded as closed. This is not
    weekday inference: the caller must supply the source open dates.
    """
    if type(start) is not date or type(end) is not date or end < start:
        raise ValueError("交易日历起止日期无效")
    opens = tuple(open_dates)
    if not opens:
        raise ValueError("开市日期列表不能为空，禁止用工作日猜测交易日")
    if any(type(day) is not date for day in opens):
        raise ValueError("开市日期必须为date")
    if len(set(opens)) != len(opens):
        raise ValueError("开市日期不能重复")
    if any(day < start or day > end for day in opens):
        raise ValueError("开市日期超出请求区间")
    open_set = set(opens)
    rows = []
    day = start
    while day <= end:
        rows.append((day, day in open_set))
        day += timedelta(days=1)
    return tuple(rows)


def ingest_trading_calendar(
    store: SQLiteMarketStore,
    *,
    exchange: str,
    start: date,
    end: date,
    open_dates: tuple[date, ...] | list[date],
    source: str,
    official: bool = False,
) -> CalendarIngestReport:
    if official:
        raise PermissionError("官方交易所休市安排尚未接入，禁止把其他来源标记为官方日历")
    rows = calendar_rows_from_open_dates(start, end, open_dates)
    payload = {
        "exchange": exchange,
        "source": source,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "rows": [(day.isoformat(), is_open) for day, is_open in rows],
    }
    digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    inserted = store.write_calendar(exchange, rows, source, digest)
    open_days = sum(1 for _, is_open in rows if is_open)
    return CalendarIngestReport(
        exchange, source, start, end, open_days, len(rows) - open_days,
        inserted, digest, False,
        AKSHARE_CALENDAR_STATUS if source.startswith("akshare") else "caller_supplied",
    )


def calendar_coverage_complete(
    store: SQLiteMarketStore, exchange: str, source: str, start: date, end: date,
) -> bool:
    """True only when every natural day in range has an explicit stored flag."""
    if type(start) is not date or type(end) is not date or end < start:
        raise ValueError("交易日历覆盖检查日期无效")
    day = start
    while day <= end:
        if store.is_open_day(exchange, day, source) is None:
            return False
        day += timedelta(days=1)
    return True


def open_sessions(
    store: SQLiteMarketStore, exchange: str, source: str, start: date, end: date,
) -> tuple[date, ...]:
    if not calendar_coverage_complete(store, exchange, source, start, end):
        raise ValueError("交易日历覆盖不完整，禁止推断缺失日期")
    sessions = []
    day = start
    while day <= end:
        if store.is_open_day(exchange, day, source) is True:
            sessions.append(day)
        day += timedelta(days=1)
    if not sessions:
        raise ValueError("区间内没有开市日")
    return tuple(sessions)

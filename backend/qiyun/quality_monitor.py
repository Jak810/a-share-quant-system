"""Independent data-quality monitor driven by stored calendar evidence.

Caller attestations are not accepted as calendar verification. Official
corporate-action and lineage feeds that are absent stay unverified.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Sequence

from .data_ingest import OHLCVBar
from .data_quality import DatasetQualityEvidence, audit_market_bars
from .market_store import SQLiteMarketStore
from .trading_calendar import calendar_coverage_complete, open_sessions
from .universe import SecurityMasterRecord


@dataclass(frozen=True)
class QualityMonitorReport:
    evidence: DatasetQualityEvidence
    calendar_complete: bool
    expected_sessions: int
    monitored_at: datetime
    notes: tuple[str, ...]


def expected_panel(
    masters: Sequence[SecurityMasterRecord],
    sessions: Sequence[date],
    as_of: date,
) -> tuple[tuple[str, date], ...]:
    rows = []
    for record in masters:
        for day in sessions:
            if day > as_of:
                continue
            if day < record.listed_on:
                continue
            if record.delisted_on is not None and day > record.delisted_on:
                continue
            rows.append((record.code, day))
    if not rows:
        raise ValueError("预期观测面板为空")
    return tuple(rows)


def monitor_market_quality(
    store: SQLiteMarketStore,
    bars: Sequence[OHLCVBar],
    masters: Sequence[SecurityMasterRecord],
    *,
    exchange: str,
    calendar_source: str,
    start: date,
    end: date,
    source_lineage_verified: bool,
    corporate_actions_point_in_time: bool,
    future_available_at_count: int = 0,
    monitored_at: datetime | None = None,
) -> QualityMonitorReport:
    """Audit bars against the stored calendar. Missing calendar days fail closed."""
    stamp = monitored_at or datetime.now(timezone.utc)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("监控时点必须带时区")
    complete = calendar_coverage_complete(store, exchange, calendar_source, start, end)
    notes = []
    if not complete:
        notes.append("TRADING_CALENDAR_INCOMPLETE")
        # Still build a panel only from known open days would hide gaps.
        # Fail closed: unverified calendar cannot produce eligible evidence.
        sessions = ()
    else:
        sessions = open_sessions(store, exchange, calendar_source, start, end)
    if not sessions:
        # audit_market_bars requires a non-empty expected panel. Use a sentinel
        # that cannot match observed bars so the dataset stays ineligible, and
        # force calendar unverified.
        if not bars:
            raise ValueError("行情快照不能为空")
        panel = ((bars[0].code, start),)
        calendar_verified = False
    else:
        panel = expected_panel(masters, sessions, end)
        calendar_verified = True
    evidence = audit_market_bars(
        bars,
        expected_observations=panel,
        source_lineage_verified=source_lineage_verified,
        corporate_actions_point_in_time=corporate_actions_point_in_time,
        trading_calendar_verified=calendar_verified,
        future_available_at_count=future_available_at_count,
    )
    if not source_lineage_verified:
        notes.append("SOURCE_LINEAGE_UNVERIFIED")
    if not corporate_actions_point_in_time:
        notes.append("CORPORATE_ACTIONS_NOT_POINT_IN_TIME")
    return QualityMonitorReport(evidence, complete, len(sessions), stamp, tuple(notes))

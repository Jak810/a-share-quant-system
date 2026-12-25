"""SQLite research market-data store with explicit provenance and idempotent writes.

This is a local research store, not a production market-data service.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Protocol, Sequence

from .data_ingest import DataBatch, OHLCVBar


@dataclass(frozen=True)
class BarRequest:
    codes: tuple[str, ...]
    start: date
    end: date
    adjustment_basis: str = "raw"

    def __post_init__(self) -> None:
        import re
        if (not isinstance(self.codes, tuple) or not self.codes
                or any(not isinstance(code, str) or not code
                       or code != code.strip() or len(code) > 32
                       or re.fullmatch(r"[A-Za-z0-9._-]+", code) is None
                       for code in self.codes)):
            raise ValueError("证券代码列表必须为规范化非空标识元组")
        if len(set(self.codes)) != len(self.codes):
            raise ValueError("证券代码列表不能重复")
        if type(self.start) is not date or type(self.end) is not date:
            raise ValueError("行情请求起止日期必须为date，不得传入datetime")
        if self.end < self.start:
            raise ValueError("结束日期不能早于开始日期")
        if self.adjustment_basis not in {"raw", "forward", "backward"}:
            raise ValueError("复权口径仅允许raw/forward/backward")


class ProviderTransportError(RuntimeError):
    """Explicit provider transport failure eligible for ordered failover."""


class MarketDataProvider(Protocol):
    """Provider contract. Implementations must return normalized, sourced bars."""
    @property
    def provider_id(self) -> str: ...
    def fetch_bars(self, request: BarRequest) -> Sequence[OHLCVBar]: ...


@dataclass(frozen=True)
class SyncReport:
    provider: str
    requested_codes: int
    received_bars: int
    inserted_bars: int
    unchanged_bars: int
    batch_sha256: str


class SQLiteMarketStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._initialize()

    @contextmanager
    def _connect(self):
        con = sqlite3.connect(self.path)
        try:
            con.execute("PRAGMA foreign_keys=ON")
            yield con
            con.commit()
        finally:
            con.close()

    def _initialize(self) -> None:
        with self._connect() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS market_bars (
                code TEXT NOT NULL, timestamp TEXT NOT NULL, source TEXT NOT NULL,
                adjustment_basis TEXT NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
                low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL,
                amount REAL NOT NULL, suspended INTEGER NOT NULL, limit_up INTEGER NOT NULL,
                limit_down INTEGER NOT NULL, batch_sha256 TEXT NOT NULL,
                PRIMARY KEY(code,timestamp,source,adjustment_basis))""")
            con.execute("""CREATE TABLE IF NOT EXISTS trading_calendar (
                exchange TEXT NOT NULL, trade_date TEXT NOT NULL, is_open INTEGER NOT NULL,
                source TEXT NOT NULL, batch_sha256 TEXT NOT NULL,
                PRIMARY KEY(exchange,trade_date,source))""")

    @staticmethod
    def _bar_values(bar: OHLCVBar, digest: str):
        return (bar.code, bar.timestamp.isoformat(), bar.source, bar.adjustment_basis,
                bar.open, bar.high, bar.low, bar.close, bar.volume, bar.amount,
                int(bar.suspended), int(bar.limit_up), int(bar.limit_down), digest)

    def write_batch(self, batch: DataBatch) -> tuple[int, int]:
        inserted = unchanged = 0
        with self._connect() as con:
            for bar in batch.bars:
                values = self._bar_values(bar, batch.sha256)
                key = values[:4]
                existing = con.execute(
                    "SELECT open,high,low,close,volume,amount,suspended,limit_up,limit_down "
                    "FROM market_bars WHERE code=? AND timestamp=? AND source=? AND adjustment_basis=?", key
                ).fetchone()
                payload = values[4:13]
                if existing is not None:
                    if tuple(existing) != payload:
                        raise ValueError(f"行情冲突，拒绝覆盖: {bar.code} {bar.timestamp.isoformat()}")
                    unchanged += 1
                    continue
                con.execute("INSERT INTO market_bars VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values)
                inserted += 1
        return inserted, unchanged

    def write_calendar(self, exchange: str, dates: Iterable[tuple[date, bool]],
                       source: str, batch_sha256: str) -> int:
        import re
        if (exchange not in {"SSE", "SZSE", "BSE"}
                or not isinstance(source, str) or not source
                or source != source.strip() or len(source) > 128
                or any(ord(char) < 32 or ord(char) == 127 for char in source)
                or not isinstance(batch_sha256, str)
                or re.fullmatch(r"[0-9a-f]{64}", batch_sha256) is None):
            raise ValueError("交易日历交易所、来源或批次哈希无效")
        rows = list(dates)
        if not rows:
            raise ValueError("交易日历记录不能为空")
        if any(not isinstance(row, tuple) or len(row) != 2 or type(row[0]) is not date
               for row in rows):
            raise ValueError("交易日历日期必须为date且每行包含开市状态")
        if len({day for day, _ in rows}) != len(rows):
            raise ValueError("交易日历日期不能重复")
        inserted = 0
        with self._connect() as con:
            for day, is_open in rows:
                if not isinstance(is_open, bool):
                    raise ValueError("开市状态必须是布尔值")
                key = (exchange, day.isoformat(), source)
                existing = con.execute(
                    "SELECT is_open,batch_sha256 FROM trading_calendar WHERE exchange=? AND trade_date=? AND source=?", key
                ).fetchone()
                if existing is not None:
                    if existing[0] != int(is_open):
                        raise ValueError(f"交易日历冲突，拒绝覆盖: {exchange} {day.isoformat()}")
                    continue
                con.execute("INSERT INTO trading_calendar VALUES (?,?,?,?,?)",
                            (exchange, day.isoformat(), int(is_open), source, batch_sha256))
                inserted += 1
        return inserted

    def load_bars(self, codes: Sequence[str], start: date, end: date,
                  source: str | None = None, adjustment_basis: str = "raw") -> tuple[OHLCVBar, ...]:
        if isinstance(codes, (str, bytes)):
            raise ValueError("codes必须为证券代码序列，不得为字符串")
        request = BarRequest(tuple(codes), start, end, adjustment_basis)
        if source is not None and (
                not isinstance(source, str) or not source or source != source.strip()
                or len(source) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in source)):
            raise ValueError("source必须为规范化来源标识")
        codes = request.codes
        start, end, adjustment_basis = request.start, request.end, request.adjustment_basis
        placeholders = ",".join("?" for _ in codes)
        sql = ("SELECT code,timestamp,open,high,low,close,volume,amount,source,adjustment_basis,"
               "suspended,limit_up,limit_down FROM market_bars WHERE code IN (" + placeholders + ") "
               "AND substr(timestamp,1,10)>=? AND substr(timestamp,1,10)<=? AND adjustment_basis=?")
        args: list[object] = [*codes, start.isoformat(), end.isoformat(), adjustment_basis]
        if source is not None:
            sql += " AND source=?"; args.append(source)
        sql += " ORDER BY timestamp,code"
        with self._connect() as con:
            rows = con.execute(sql, args).fetchall()
        if source is None:
            seen: set[tuple[str, str]] = set()
            for row in rows:
                key = (row[0], row[1])
                if key in seen:
                    raise ValueError("同一证券时间存在多个数据来源，请明确指定source")
                seen.add(key)
        bars = []
        for row in rows:
            flags = row[10:13]
            if any(type(flag) is not int or flag not in (0, 1) for flag in flags):
                raise ValueError("本地行情库包含无效停牌/涨跌停标志")
            bars.append(OHLCVBar(
                row[0], datetime.fromisoformat(row[1]), *row[2:10],
                bool(row[10]), bool(row[11]), bool(row[12]),
            ))
        return tuple(bars)

    def audit_dataset(
        self, codes: Sequence[str], start: date, end: date, *,
        source: str, adjustment_basis: str,
        expected_observations,
        source_lineage_verified: bool,
        corporate_actions_point_in_time: bool,
        trading_calendar_verified: bool,
        future_available_at_count: int,
    ):
        """Audit a selected store snapshot against an explicit expected panel.

        The expected panel must come from verified exchange sessions and
        point-in-time security lifecycles. External attestations are mandatory
        inputs; the store does not manufacture them.
        """
        from .data_quality import audit_market_bars
        bars = self.load_bars(codes, start, end, source=source,
                              adjustment_basis=adjustment_basis)
        if not bars:
            raise ValueError("指定范围内没有行情数据")
        return audit_market_bars(
            bars, expected_observations=expected_observations,
            source_lineage_verified=source_lineage_verified,
            corporate_actions_point_in_time=corporate_actions_point_in_time,
            trading_calendar_verified=trading_calendar_verified,
            future_available_at_count=future_available_at_count,
        )

    def is_open_day(self, exchange: str, day: date, source: str) -> bool | None:
        if (exchange not in {"SSE", "SZSE", "BSE"} or type(day) is not date
                or not isinstance(source, str) or not source or source != source.strip()
                or len(source) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in source)):
            raise ValueError("交易日历查询参数无效")
        with self._connect() as con:
            row = con.execute("SELECT is_open FROM trading_calendar WHERE exchange=? AND trade_date=? AND source=?",
                              (exchange, day.isoformat(), source)).fetchone()
        return None if row is None else bool(row[0])


def sync_provider(provider: MarketDataProvider, request: BarRequest,
                  store: SQLiteMarketStore) -> SyncReport:
    if not isinstance(request, BarRequest) or not isinstance(store, SQLiteMarketStore):
        raise TypeError("sync_provider必须接收BarRequest和SQLiteMarketStore")
    if not callable(getattr(provider, "fetch_bars", None)):
        raise TypeError("行情供应商必须提供可调用fetch_bars")
    provider_id = getattr(provider, "provider_id", None)
    if (not isinstance(provider_id, str) or not provider_id
            or provider_id != provider_id.strip() or len(provider_id) > 128
            or any(ord(char) < 32 or ord(char) == 127 for char in provider_id)):
        raise ValueError("供应商标识必须为规范化非空字符串")
    bars = tuple(provider.fetch_bars(request))
    if not bars:
        raise ValueError("供应商未返回行情数据")
    if any(not isinstance(bar, OHLCVBar) for bar in bars):
        raise TypeError("供应商必须返回OHLCVBar序列")
    keys = [(bar.code, bar.timestamp) for bar in bars]
    if len(set(keys)) != len(keys):
        raise ValueError("供应商返回重复证券与时间记录")
    if any(bar.source != provider_id for bar in bars):
        raise ValueError("行情来源与供应商标识不一致")
    if any(bar.code not in request.codes
           or not (request.start <= bar.timestamp.date() <= request.end)
           or bar.adjustment_basis != request.adjustment_basis for bar in bars):
        raise ValueError("供应商返回了请求范围之外或复权口径不符的数据")
    received_codes = {bar.code for bar in bars}
    missing_codes = tuple(sorted(set(request.codes) - received_codes))
    if missing_codes:
        raise ValueError("供应商未覆盖全部请求证券:" + ",".join(missing_codes))
    import hashlib
    ordered = tuple(sorted(bars, key=lambda bar: (bar.timestamp, bar.code)))
    canonical = "\n".join(
        "|".join(map(str, store._bar_values(bar, "")[:-1])) for bar in ordered
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    batch = DataBatch(ordered, provider_id, digest, len(ordered), request.adjustment_basis)
    inserted, unchanged = store.write_batch(batch)
    return SyncReport(provider_id, len(request.codes), len(ordered), inserted, unchanged, digest)

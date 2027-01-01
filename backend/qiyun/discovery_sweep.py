"""Restart-safe orchestration for paginated, metadata-only research discovery."""
from __future__ import annotations
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import math
from pathlib import Path
import sqlite3
import time
from typing import Callable, Mapping, Protocol
from .global_research import AlgorithmDiscovery, GlobalAlgorithmDiscoveryInbox

class PagedDiscoveryConnector(Protocol):
    def search_page(self, query: str, *, limit: int, cursor: str | None,
                    discovered_by: str): ...

@dataclass(frozen=True)
class DiscoverySweepResult:
    source: str
    query_sha256: str
    pages_processed: int
    records_ingested: int
    next_cursor: str | None
    complete: bool

class PersistentDiscoverySweep:
    """Durable cursors, bounded retries, idempotent ingestion and interval schedules."""
    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        if not isinstance(database, (str, Path)) or str(database).strip() in {"", ":memory:"}:
            raise ValueError("discovery sweep requires a persistent SQLite path")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.database = str(Path(database).resolve())
        self.timeout = float(timeout)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._db()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS discovery_sweep_state(
                source TEXT NOT NULL, query_sha256 TEXT NOT NULL, query TEXT NOT NULL,
                cursor TEXT, completed INTEGER NOT NULL DEFAULT 0,
                pages_total INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL,
                PRIMARY KEY(source, query_sha256))""")
            db.execute("""CREATE TABLE IF NOT EXISTS discovery_schedules(
                source TEXT NOT NULL, query_sha256 TEXT NOT NULL, query TEXT NOT NULL,
                interval_seconds REAL NOT NULL, next_run_at TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY(source, query_sha256))""")

    def _db(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return db

    @staticmethod
    def _aware(value: datetime, name: str) -> str:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _query_key(query: str) -> str:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be non-empty")
        return sha256(query.strip().encode("utf-8")).hexdigest()

    @staticmethod
    def _retryable(error: Exception) -> bool:
        if isinstance(error, (TimeoutError, ConnectionError, OSError)):
            return True
        message = str(error).casefold()
        return isinstance(error, RuntimeError) and any(
            token in message for token in ("429", "500", "502", "503", "504", "rate limit", "temporarily unavailable"))

    def sweep(self, *, source: str, query: str, connector: PagedDiscoveryConnector,
              inbox: GlobalAlgorithmDiscoveryInbox, limit: int = 50, max_pages: int = 10,
              retries: int = 3, backoff_seconds: float = 0.25,
              sleep: Callable[[float], None] = time.sleep,
              now: datetime | None = None) -> DiscoverySweepResult:
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source must be non-empty")
        if not callable(getattr(connector, "search_page", None)):
            raise TypeError("connector must expose search_page")
        if not isinstance(inbox, GlobalAlgorithmDiscoveryInbox):
            raise TypeError("inbox must be GlobalAlgorithmDiscoveryInbox")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be 1..100")
        if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be positive")
        if isinstance(retries, bool) or not isinstance(retries, int) or retries < 1:
            raise ValueError("retries must be positive")
        if isinstance(backoff_seconds, bool) or not isinstance(backoff_seconds, (int, float)) or not math.isfinite(backoff_seconds) or backoff_seconds < 0:
            raise ValueError("backoff_seconds must be finite and non-negative")
        if not callable(sleep):
            raise TypeError("sleep must be callable")
        timestamp = self._aware(now or datetime.now(timezone.utc), "now")
        key, source = self._query_key(query), source.strip()
        with closing(self._db()) as db:
            db.execute("INSERT OR IGNORE INTO discovery_sweep_state(source,query_sha256,query,cursor,completed,pages_total,updated_at) VALUES(?,?,?,NULL,0,0,?)",
                       (source, key, query.strip(), timestamp))
            row = db.execute("SELECT query,cursor,completed,pages_total FROM discovery_sweep_state WHERE source=? AND query_sha256=?",
                             (source, key)).fetchone()
            if row[0] != query.strip():
                raise ValueError("query hash collision")
            cursor = None if row[2] else row[1]
            pages_total = 0 if row[2] else row[3]
        pages = records = 0
        complete = False
        while pages < max_pages:
            for attempt in range(retries):
                try:
                    discoveries, next_cursor = connector.search_page(
                        query.strip(), limit=limit, cursor=cursor, discovered_by=source)
                    break
                except Exception as exc:
                    if not self._retryable(exc) or attempt + 1 >= retries:
                        raise
                    sleep(min(30.0, float(backoff_seconds) * (2 ** attempt)))
            if not isinstance(discoveries, (tuple, list)) or any(not isinstance(x, AlgorithmDiscovery) for x in discoveries):
                raise TypeError("connector returned invalid discovery records")
            if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor or next_cursor == cursor):
                raise ValueError("connector cursor failed to advance")
            if not discoveries and next_cursor is not None:
                raise ValueError("empty discovery page cannot advance cursor")
            for item in discoveries:
                inbox.ingest(item)
                records += 1
            pages += 1
            pages_total += 1
            complete = next_cursor is None
            # Checkpoint only after all idempotent inbox writes have completed.
            with closing(self._db()) as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""UPDATE discovery_sweep_state SET cursor=?,completed=?,pages_total=?,updated_at=?
                    WHERE source=? AND query_sha256=?""",
                    (next_cursor, int(complete), pages_total, timestamp, source, key))
                db.commit()
            cursor = next_cursor
            if complete:
                break
        return DiscoverySweepResult(source, key, pages, records, cursor, complete)

    def schedule(self, *, source: str, query: str, interval_seconds: float,
                 first_run_at: datetime) -> None:
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source must be non-empty")
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, (int, float)) or not math.isfinite(interval_seconds) or interval_seconds <= 0:
            raise ValueError("interval_seconds must be finite and positive")
        next_run = self._aware(first_run_at, "first_run_at")
        key = self._query_key(query)
        with closing(self._db()) as db:
            db.execute("""INSERT INTO discovery_schedules(source,query_sha256,query,interval_seconds,next_run_at,enabled)
                VALUES(?,?,?,?,?,1) ON CONFLICT(source,query_sha256) DO UPDATE SET
                query=excluded.query,interval_seconds=excluded.interval_seconds,next_run_at=excluded.next_run_at,enabled=1""",
                (source.strip(), key, query.strip(), float(interval_seconds), next_run))

    def run_due(self, *, connectors: Mapping[str, PagedDiscoveryConnector],
                inbox: GlobalAlgorithmDiscoveryInbox, now: datetime,
                limit: int = 50, max_pages: int = 10, retries: int = 3,
                backoff_seconds: float = 0.25,
                sleep: Callable[[float], None] = time.sleep):
        now_text = self._aware(now, "now")
        with closing(self._db()) as db:
            due = db.execute("""SELECT source,query,interval_seconds FROM discovery_schedules
                WHERE enabled=1 AND next_run_at<=? ORDER BY next_run_at,source,query_sha256""",
                (now_text,)).fetchall()
        results = []
        for source, query, interval in due:
            connector = connectors.get(source)
            if connector is None:
                continue
            result = self.sweep(source=source, query=query, connector=connector, inbox=inbox,
                limit=limit, max_pages=max_pages, retries=retries,
                backoff_seconds=backoff_seconds, sleep=sleep, now=now)
            results.append(result)
            next_run = (now.astimezone(timezone.utc) + timedelta(seconds=interval)).isoformat()
            with closing(self._db()) as db:
                db.execute("UPDATE discovery_schedules SET next_run_at=? WHERE source=? AND query_sha256=?",
                           (next_run, source, self._query_key(query)))
        return tuple(results)

"""Auditable daily market-data update orchestration.

This is an invocation-driven task runner. An external scheduler (cron, GitHub
Actions, etc.) may call it; importing the package never starts background work.
"""
from __future__ import annotations

import json
import hashlib
import math
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Sequence

from .market_store import BarRequest, MarketDataProvider, SQLiteMarketStore
from .dataset_provenance import SignedDatasetManifest
from .data_ingest import OHLCV_SCHEMA_SHA256
from .provider_sync import sync_with_failover
from .quality import CoverageReport, audit_coverage


@dataclass(frozen=True)
class DailyUpdateReport:
    run_id: str
    run_key: str
    status: str
    attempts: int
    provider: str | None
    inserted_bars: int
    unchanged_bars: int
    coverage_complete: bool | None
    error: str | None
    batch_sha256: str | None = None
    available_through: str | None = None
    retrieved_at: str | None = None


@contextmanager
def _db(path: str):
    con = sqlite3.connect(path)
    try:
        yield con
        con.commit()
    finally:
        con.close()


class UpdateRunStore:
    """SQLite task history with unique run keys and immutable terminal results."""
    def __init__(self, path: str | Path):
        self.path = str(path)
        with _db(self.path) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS update_runs (
                run_key TEXT PRIMARY KEY, run_id TEXT NOT NULL, status TEXT NOT NULL,
                started_at TEXT NOT NULL, finished_at TEXT, attempts INTEGER NOT NULL,
                provider TEXT, inserted_bars INTEGER NOT NULL DEFAULT 0,
                unchanged_bars INTEGER NOT NULL DEFAULT 0, coverage_complete INTEGER,
                error TEXT, report_json TEXT, batch_sha256 TEXT)""")
            columns = {row[1] for row in con.execute("PRAGMA table_info(update_runs)")}
            if "batch_sha256" not in columns:
                con.execute("ALTER TABLE update_runs ADD COLUMN batch_sha256 TEXT")

    def get(self, run_key: str) -> DailyUpdateReport | None:
        with _db(self.path) as con:
            row = con.execute("""SELECT run_id,run_key,status,attempts,provider,inserted_bars,
                unchanged_bars,coverage_complete,error,report_json,batch_sha256
                FROM update_runs WHERE run_key=?""", (run_key,)).fetchone()
        if row is None:
            return None
        if row[9]:
            return DailyUpdateReport(**json.loads(row[9]))
        return DailyUpdateReport(row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                                 None if row[7] is None else bool(row[7]), row[8], row[10])

    def start(self, run_key: str, run_id: str,
              started_at: datetime | None = None) -> None:
        stamp = started_at or datetime.now(timezone.utc)
        if not isinstance(stamp, datetime) or stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError("started_at必须为带时区datetime")
        with _db(self.path) as con:
            con.execute("INSERT INTO update_runs(run_key,run_id,status,started_at,attempts) VALUES(?,?,?,?,0)",
                        (run_key, run_id, "running", stamp.isoformat()))

    def recover_stale(
        self, run_key: str, *, now: datetime, minimum_age: timedelta,
        is_running: Callable[[str], bool],
    ) -> bool:
        """Fail a stale run only after an external liveness authority confirms death."""
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now必须为带时区datetime")
        if not isinstance(minimum_age, timedelta) or minimum_age.total_seconds() <= 0:
            raise ValueError("minimum_age必须为正timedelta")
        if not callable(is_running):
            raise TypeError("is_running必须为可调用的进程状态验证器")
        with _db(self.path) as con:
            row = con.execute(
                "SELECT run_id,status,started_at FROM update_runs WHERE run_key=?",
                (run_key,),
            ).fetchone()
        if row is None or row[1] != "running":
            return False
        run_id, _, started_text = row
        started_at = datetime.fromisoformat(started_text)
        if now < started_at or now - started_at < minimum_age:
            return False
        if is_running(run_id) is not False:
            return False
        with _db(self.path) as con:
            con.execute("BEGIN IMMEDIATE")
            current = con.execute(
                """SELECT run_id,status,started_at,attempts,provider,inserted_bars,
                          unchanged_bars,coverage_complete,batch_sha256
                   FROM update_runs WHERE run_key=?""",
                (run_key,),
            ).fetchone()
            if (current is None or current[0] != run_id or current[1] != "running"
                    or current[2] != started_text):
                con.rollback()
                return False
            report = DailyUpdateReport(
                run_id=run_id, run_key=run_key, status="failed",
                attempts=current[3], provider=current[4],
                inserted_bars=current[5], unchanged_bars=current[6],
                coverage_complete=None if current[7] is None else bool(current[7]),
                error="ProcessLost: stale update process confirmed not running",
                batch_sha256=current[8],
            )
            changed = con.execute(
                """UPDATE update_runs SET status='failed',finished_at=?,error=?,report_json=?
                   WHERE run_key=? AND run_id=? AND status='running'""",
                (now.isoformat(), report.error,
                 json.dumps(asdict(report), ensure_ascii=False), run_key, run_id),
            ).rowcount
            if changed != 1:
                con.rollback()
                return False
        return True

    def finish(self, report: DailyUpdateReport) -> DailyUpdateReport:
        finished_at = datetime.now(timezone.utc).isoformat()
        final_report = replace(report, retrieved_at=finished_at)
        with _db(self.path) as con:
            changed = con.execute("""UPDATE update_runs SET status=?,finished_at=?,attempts=?,provider=?,
                inserted_bars=?,unchanged_bars=?,coverage_complete=?,error=?,report_json=?,batch_sha256=?
                WHERE run_key=? AND run_id=? AND status='running'""",
                (final_report.status, finished_at, final_report.attempts,
                 final_report.provider, final_report.inserted_bars, final_report.unchanged_bars,
                 None if final_report.coverage_complete is None else int(final_report.coverage_complete),
                 final_report.error, json.dumps(asdict(final_report), ensure_ascii=False), final_report.batch_sha256,
                 final_report.run_key, final_report.run_id)).rowcount
            if changed != 1:
                raise RuntimeError("更新任务租约已失效或已被恢复，拒绝覆盖终态记录")
        return final_report


def sign_daily_update_snapshot(
    report: DailyUpdateReport, *, run_store: UpdateRunStore,
    dataset_id: str, signer_key_id: str, signer: Callable[[str, bytes], str],
) -> SignedDatasetManifest:
    """Turn a successful, hashed daily update into a signed point-in-time manifest.

    The signer and its key lifecycle are externally governed. This helper binds
    the run evidence; it does not certify provider truth or completeness.
    """
    if not isinstance(report, DailyUpdateReport) or not isinstance(run_store, UpdateRunStore):
        raise TypeError("必须提供DailyUpdateReport和持久化UpdateRunStore")
    persisted = run_store.get(report.run_key)
    if persisted != report:
        raise PermissionError("日更报告与持久化任务记录不一致")
    if (report.status != "success" or report.coverage_complete is not True
            or not report.provider or not report.batch_sha256
            or not report.available_through or not report.retrieved_at):
        raise PermissionError("只有覆盖完整且持久化成功的日更任务才能签发数据集清单")
    if not callable(signer):
        raise TypeError("signer必须为可调用签名器")
    retrieved_at = datetime.fromisoformat(report.retrieved_at)
    available_through = datetime.fromisoformat(report.available_through)
    unsigned = SignedDatasetManifest(
        provider_id=report.provider, dataset_id=dataset_id,
        snapshot_id=report.run_id, dataset_sha256=report.batch_sha256,
        schema_sha256=OHLCV_SCHEMA_SHA256, retrieved_at=retrieved_at,
        available_through=available_through, signer_key_id=signer_key_id,
        signature="signature-pending",
    )
    signature = signer(signer_key_id, unsigned.signed_payload())
    if not isinstance(signature, str) or not signature or signature == "signature-pending":
        raise ValueError("签名器未返回有效签名")
    return SignedDatasetManifest(
        provider_id=report.provider, dataset_id=dataset_id,
        snapshot_id=report.run_id, dataset_sha256=report.batch_sha256,
        schema_sha256=OHLCV_SCHEMA_SHA256, retrieved_at=retrieved_at,
        available_through=available_through, signer_key_id=signer_key_id,
        signature=signature,
    )


def build_daily_update_run_key(
    *, as_of: date, request: BarRequest, providers: Sequence[MarketDataProvider],
    expected_sessions: Sequence[str], market_store: SQLiteMarketStore,
    run_label: str = "",
) -> str:
    """Bind idempotency to the complete data-universe and provider request scope."""
    if type(as_of) is not date or not isinstance(request, BarRequest):
        raise ValueError("as_of和request类型无效")
    if not isinstance(market_store, SQLiteMarketStore):
        raise TypeError("market_store必须为SQLiteMarketStore")
    if (not isinstance(providers, Sequence) or isinstance(providers, (str, bytes))
            or not providers):
        raise ValueError("至少需要一个行情供应商")
    provider_ids = [getattr(provider, "provider_id", None) for provider in providers]
    if any(not isinstance(pid, str) or not pid or pid != pid.strip()
           or len(pid) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in pid)
           for pid in provider_ids):
        raise ValueError("供应商标识必须为规范化非空字符串")
    if len(set(provider_ids)) != len(provider_ids):
        raise ValueError("供应商优先级列表不得包含重复标识")
    if (not isinstance(expected_sessions, Sequence)
            or isinstance(expected_sessions, (str, bytes)) or not expected_sessions):
        raise ValueError("必须提供可信交易日历中的预期交易日")
    sessions = tuple(sorted(date.fromisoformat(item).isoformat() for item in expected_sessions))
    if len(set(sessions)) != len(sessions):
        raise ValueError("预期交易日不得重复")
    if any(not request.start.isoformat() <= session <= request.end.isoformat() for session in sessions):
        raise ValueError("预期交易日必须位于行情请求日期范围内")
    if (not isinstance(run_label, str) or run_label != run_label.strip()
            or len(run_label) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in run_label)):
        raise ValueError("run_label必须为规范化字符串")
    identity = {
        "as_of": as_of.isoformat(),
        "codes": sorted(request.codes),
        "start": request.start.isoformat(),
        "end": request.end.isoformat(),
        "adjustment_basis": request.adjustment_basis,
        "schema_sha256": OHLCV_SCHEMA_SHA256,
        "expected_sessions": sessions,
        "provider_priority": provider_ids,
        "market_store": market_store.path,
        "run_label": run_label,
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return f"{as_of.isoformat()}:{digest}"


def run_daily_update(*, providers: Sequence[MarketDataProvider], request: BarRequest,
                     market_store: SQLiteMarketStore, run_store: UpdateRunStore,
                     expected_sessions: Sequence[str], max_attempts: int = 2,
                     retry_delay_seconds: float = 0, run_label: str = "",
                     sleeper: Callable[[float], None] = time.sleep,
                     now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> DailyUpdateReport:
    """Run one idempotent update; retries provider failures, then audits coverage.

    The caller supplies a trusted trading calendar and complete intended universe.
    Unknown calendar coverage is never inferred from weekdays.
    """
    if (not isinstance(request, BarRequest)
            or not isinstance(market_store, SQLiteMarketStore)
            or not isinstance(run_store, UpdateRunStore)
            or isinstance(max_attempts, bool) or not isinstance(max_attempts, int)
            or max_attempts < 1 or max_attempts > 10 or isinstance(retry_delay_seconds, bool)
            or not isinstance(retry_delay_seconds, (int, float))
            or not math.isfinite(retry_delay_seconds) or retry_delay_seconds < 0
            or not isinstance(run_label, str) or not callable(now)):
        raise ValueError("请求、存储、供应商、重试次数或重试间隔无效")
    if (not isinstance(expected_sessions, Sequence)
            or isinstance(expected_sessions, (str, bytes)) or not expected_sessions):
        raise ValueError("必须提供可信交易日历中的预期交易日")
    sessions = tuple(sorted(date.fromisoformat(session).isoformat() for session in expected_sessions))
    if len(set(sessions)) != len(sessions):
        raise ValueError("预期交易日不得重复")
    if any(not request.start.isoformat() <= session <= request.end.isoformat() for session in sessions):
        raise ValueError("预期交易日必须位于行情请求日期范围内")
    current = now()
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now必须返回带时区datetime")
    day = current.date()
    run_key = build_daily_update_run_key(
        as_of=day, request=request, providers=providers,
        expected_sessions=sessions, market_store=market_store,
        run_label=run_label,
    )
    prior = run_store.get(run_key)
    if prior is not None:
        if prior.status == "success":
            return prior
        if prior.status == "running":
            raise RuntimeError("同一更新任务仍在运行，拒绝并发重复执行")
        raise RuntimeError("同一任务已有失败记录；请更换明确的run key或人工检查后重试")
    run_id = str(uuid.uuid4())
    run_store.start(run_key, run_id, started_at=current)
    attempts = 0
    provider_name = None
    inserted = unchanged = 0
    batch_sha256: str | None = None
    available_through: str | None = None
    coverage_ok: bool | None = None
    error = None
    status = "failed"
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        try:
            result = sync_with_failover(providers, request, market_store)
            provider_name = result.sync.provider
            inserted, unchanged = result.sync.inserted_bars, result.sync.unchanged_bars
            batch_sha256 = result.sync.batch_sha256
            bars = market_store.load_bars(request.codes, request.start, request.end,
                                          source=provider_name, adjustment_basis=request.adjustment_basis)
            latest_bar_time = max((bar.timestamp for bar in bars), default=None)
            available_through = latest_bar_time.isoformat() if latest_bar_time is not None else None
            coverage: CoverageReport = audit_coverage(bars, request.codes, sessions, provider_name)
            coverage_ok = coverage.complete
            if not coverage_ok:
                missing = len(coverage.missing)
                unexpected = len(coverage.unexpected)
                duplicates = len(coverage.duplicate_keys)
                raise ValueError(f"行情覆盖审计失败：缺失{missing}条、意外{unexpected}条、重复{duplicates}条")
            status = "success"
            break
        except Exception as exc:
            safe_message = (
                isinstance(exc, (ValueError, TypeError, PermissionError))
                or (isinstance(exc, RuntimeError)
                    and str(exc).startswith("所有行情供应商均获取失败"))
            )
            error = f"{type(exc).__name__}: {exc}" if safe_message else type(exc).__name__
            # Contract/data-quality errors are not retryable. Retry only provider
            # fetch exhaustion; sync_with_failover gives this explicit prefix.
            if not str(exc).startswith("所有行情供应商均获取失败") or attempt == max_attempts:
                break
            if retry_delay_seconds:
                sleeper(retry_delay_seconds * attempt)
    report = DailyUpdateReport(
        run_id, run_key, status, attempts, provider_name,
        inserted, unchanged, coverage_ok, error, batch_sha256, available_through,
    )
    return run_store.finish(report)

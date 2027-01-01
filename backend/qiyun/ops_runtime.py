"""Persistent scheduling, monitoring, alerts, backup and deployment isolation.

This is a single-host research/paper runtime. Multi-host HA and regional DR
remain unavailable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sqlite3

from .database_recovery import backup_database, check_database
from .runtime_guard import assert_mode_isolation, health_check


HA_STATUS = "blocked"
DR_STATUS = "single_host_backup_only"


@dataclass(frozen=True)
class ScheduledJob:
    job_id: str
    run_at: datetime
    kind: str
    status: str


class PersistentScheduler:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with sqlite3.connect(self.path) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS scheduled_jobs (
                job_id TEXT PRIMARY KEY, run_at TEXT NOT NULL, kind TEXT NOT NULL,
                status TEXT NOT NULL)""")

    def schedule(self, job_id: str, run_at: datetime, kind: str) -> None:
        if run_at.tzinfo is None or run_at.utcoffset() is None:
            raise ValueError("调度时间必须带时区")
        if kind not in {"daily_update", "quality_monitor", "paper_report", "backup"}:
            raise ValueError("未知调度任务")
        with sqlite3.connect(self.path) as con:
            con.execute(
                "INSERT INTO scheduled_jobs(job_id, run_at, kind, status) VALUES (?,?,?,?)",
                (job_id, run_at.isoformat(), kind, "PENDING"),
            )

    def due(self, now: datetime) -> tuple[ScheduledJob, ...]:
        if now.tzinfo is None:
            raise ValueError("当前时间必须带时区")
        with sqlite3.connect(self.path) as con:
            rows = con.execute(
                "SELECT job_id, run_at, kind, status FROM scheduled_jobs WHERE status='PENDING'"
            ).fetchall()
        jobs = []
        for job_id, run_at, kind, status in rows:
            stamp = datetime.fromisoformat(run_at)
            if stamp <= now:
                jobs.append(ScheduledJob(job_id, stamp, kind, status))
        return tuple(jobs)

    def mark_done(self, job_id: str) -> None:
        with sqlite3.connect(self.path) as con:
            changed = con.execute(
                "UPDATE scheduled_jobs SET status='DONE' WHERE job_id=? AND status='PENDING'",
                (job_id,),
            ).rowcount
        if changed != 1:
            raise ValueError("任务不存在或已完成")


class AlertLog:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def emit(self, severity: str, message: str, at: datetime) -> None:
        if severity not in {"info", "warning", "critical"}:
            raise ValueError("告警级别无效")
        if at.tzinfo is None:
            raise ValueError("告警时间必须带时区")
        self.items.append({"severity": severity, "message": message, "at": at.isoformat()})


def monitor_and_alert(*, mode: str, database: str | Path | None, data_ok: bool,
                      alerts: AlertLog, now: datetime) -> dict:
    assert_mode_isolation(mode)
    report = health_check(mode=mode, database=database, data_ok=data_ok)
    if not report.ok:
        alerts.emit("critical", ",".join(report.alerts), now)
    return {"ok": report.ok, "alerts": report.alerts, "ha": HA_STATUS, "dr": DR_STATUS}


def backup_runtime_database(source: str | Path, destination: str | Path) -> dict:
    return backup_database(source, destination)


def recover_check(path: str | Path) -> dict:
    return check_database(path)


def assert_deployment_isolation(mode: str, config: dict | None = None) -> None:
    assert_mode_isolation(mode, config)
    if mode == "live":
        raise PermissionError("部署隔离禁止实盘模式")

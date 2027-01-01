"""Runtime isolation, health checks and credential guards.

Research, backtest, paper, broker sandbox and live modes are distinct. Paper
mode rejects live credentials and live endpoints. Existing mobile deployment
and authentication are left unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .database_recovery import check_database
from .simulated_broker import SimulatedBroker


MODES = ("research", "backtest", "paper", "broker_sandbox", "live")
LIVE_ENDPOINT_MARKERS = ("live-broker", "trade.broker", "real-order")
LIVE_CREDENTIAL_KEYS = {
    "broker_password", "broker_token", "api_secret", "real_account",
    "trade_password", "production_key", "live_broker_token",
}


@dataclass(frozen=True)
class HealthReport:
    mode: str
    ok: bool
    checks: tuple[str, ...]
    alerts: tuple[str, ...]


def assert_mode_isolation(mode: str, config: Mapping | None = None) -> None:
    if mode not in MODES:
        raise ValueError("未知运行模式")
    if mode == "live":
        raise PermissionError("实盘模式未授权，系统保持研究/模拟隔离")
    config = dict(config or {})
    SimulatedBroker.reject_real_credentials(config)
    lowered = {str(key).lower() for key in config}
    if mode == "paper" and lowered & LIVE_CREDENTIAL_KEYS:
        raise PermissionError("PAPER模式不得读取实盘凭证")
    endpoint = str(config.get("broker_endpoint", "")).lower()
    if mode in {"research", "backtest", "paper"} and any(marker in endpoint for marker in LIVE_ENDPOINT_MARKERS):
        raise PermissionError("研究/回测/PAPER不得访问实盘端点")


def health_check(*, mode: str, database: str | Path | None = None,
                 data_ok: bool = True, service_ok: bool = True) -> HealthReport:
    assert_mode_isolation(mode)
    checks = [f"mode:{mode}"]
    alerts = []
    if not data_ok:
        alerts.append("DATA_UNRELIABLE")
    if not service_ok:
        alerts.append("SERVICE_UNRELIABLE")
    if database is not None:
        report = check_database(database)
        checks.append("database_integrity")
        if not report["ok"]:
            alerts.append("DATABASE_INTEGRITY")
    ok = not alerts
    return HealthReport(mode, ok, tuple(checks), tuple(alerts))

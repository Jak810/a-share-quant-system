"""Autonomous research orchestration over existing discovery, signals and registries.

Research and simulation may run without per-experiment human approval. Failed
fingerprints are remembered and not repeated without new evidence. Live trading
permission is never issued here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Mapping, Sequence

from .backtest import EventBacktester, FeeSchedule, HistoricalBar
from .strategy_families import (
    FAMILY_DEFAULT_PARAMETERS, FAMILY_IMPLEMENTATION_STATUS, canonicalize_family,
    generate_family_orders,
)


STRATEGY_FAMILIES = tuple(FAMILY_IMPLEMENTATION_STATUS)

IMPLEMENTED_BASELINES = {
    name: name for name, status in FAMILY_IMPLEMENTATION_STATUS.items()
    if status != "blocked"
}


@dataclass(frozen=True)
class ResearchExperimentRecord:
    fingerprint: str
    family: str
    status: str
    net_return: float | None
    reason: str


class FailedExperimentMemory:
    def __init__(self, database: str | Path):
        raw = str(database)
        if raw == ":memory:" or raw.startswith("file:"):
            raise ValueError("失败实验记忆必须持久化")
        self.database = str(Path(database).expanduser().resolve())
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS research_memory(
                fingerprint TEXT PRIMARY KEY, family TEXT NOT NULL,
                status TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
                reason TEXT NOT NULL, recorded_at TEXT NOT NULL)""")

    def fingerprint(self, family: str, parameters: dict, dataset_sha256: str) -> str:
        payload = json.dumps({
            "family": family, "parameters": parameters, "dataset_sha256": dataset_sha256,
        }, sort_keys=True, separators=(",", ":"))
        return sha256(payload.encode()).hexdigest()

    def should_skip(self, fingerprint: str, evidence_sha256: str) -> bool:
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "SELECT status,evidence_sha256 FROM research_memory WHERE fingerprint=?",
                (fingerprint,),
            ).fetchone()
        return bool(row and row[0] == "FAILED" and row[1] == evidence_sha256)

    def record(self, fingerprint: str, family: str, status: str,
               evidence_sha256: str, reason: str, recorded_at: datetime) -> None:
        if recorded_at.tzinfo is None:
            raise ValueError("记录时间必须带时区")
        with sqlite3.connect(self.database) as db:
            db.execute(
                """INSERT OR REPLACE INTO research_memory(
                    fingerprint,family,status,evidence_sha256,reason,recorded_at)
                   VALUES(?,?,?,?,?,?)""",
                (fingerprint, family, status, evidence_sha256, reason,
                 recorded_at.astimezone(timezone.utc).isoformat()),
            )


def run_family_baseline(
    family: str, bars: Sequence[HistoricalBar], fees: FeeSchedule,
    parameters: Mapping | None = None,
) -> float:
    canonical = canonicalize_family(family)
    if FAMILY_IMPLEMENTATION_STATUS[canonical] == "blocked":
        generate_family_orders(canonical, bars, parameters)
    orders = generate_family_orders(canonical, bars, parameters or FAMILY_DEFAULT_PARAMETERS[canonical])
    report = EventBacktester(100000, fees).run(bars, orders)
    return report.net_return


def flag_deterioration(*, recent_sharpe: float, baseline_sharpe: float,
                       recent_drawdown: float, max_drawdown: float) -> tuple[str, ...]:
    flags = []
    if recent_sharpe < baseline_sharpe * 0.5:
        flags.append("SHARPE_DETERIORATION")
    if recent_drawdown > max_drawdown:
        flags.append("DRAWDOWN_INVALIDATION")
    if recent_sharpe <= 0:
        flags.append("NON_POSITIVE_RECENT_SHARPE")
    return tuple(flags)

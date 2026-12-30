"""Versioned autonomous strategy evolution for research and paper only.

Degraded strategies are paused or rolled back under predefined rules. Qualified
versions may enter isolated paper trading. Live authorization remains human-only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .autonomous_research import flag_deterioration
from .paper_admission import LIVE_PERMISSION


@dataclass(frozen=True)
class StrategyVersion:
    strategy_id: str
    version: str
    parameter_sha256: str
    status: str
    paper_trading: bool
    live_permission: bool


class StrategyEvolutionRegistry:
    def __init__(self, database: str | Path):
        raw = str(database)
        if raw == ":memory:" or raw.startswith("file:"):
            raise ValueError("策略进化登记必须持久化")
        self.database = str(Path(database).expanduser().resolve())
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS strategy_versions(
                strategy_id TEXT NOT NULL, version TEXT NOT NULL,
                parameter_sha256 TEXT NOT NULL, status TEXT NOT NULL,
                paper_trading INTEGER NOT NULL, live_permission INTEGER NOT NULL,
                recorded_at TEXT NOT NULL, PRIMARY KEY(strategy_id, version))""")
            db.execute("""CREATE TABLE IF NOT EXISTS strategy_events(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                strategy_id TEXT NOT NULL, version TEXT NOT NULL,
                event_type TEXT NOT NULL, reason TEXT NOT NULL, recorded_at TEXT NOT NULL)""")

    def register(self, strategy_id: str, version: str, parameters: dict,
                 recorded_at: datetime) -> StrategyVersion:
        digest = sha256(json.dumps(parameters, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with sqlite3.connect(self.database) as db:
            db.execute(
                """INSERT INTO strategy_versions(
                    strategy_id,version,parameter_sha256,status,paper_trading,live_permission,recorded_at)
                   VALUES(?,?,?,?,0,0,?)""",
                (strategy_id, version, digest, "RESEARCH", recorded_at.astimezone(timezone.utc).isoformat()),
            )
            db.execute(
                "INSERT INTO strategy_events(strategy_id,version,event_type,reason,recorded_at) VALUES(?,?,?,?,?)",
                (strategy_id, version, "REGISTERED", "new_version", recorded_at.astimezone(timezone.utc).isoformat()),
            )
        return self.get(strategy_id, version)

    def get(self, strategy_id: str, version: str) -> StrategyVersion:
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "SELECT strategy_id,version,parameter_sha256,status,paper_trading,live_permission "
                "FROM strategy_versions WHERE strategy_id=? AND version=?",
                (strategy_id, version),
            ).fetchone()
        if row is None:
            raise KeyError("策略版本不存在")
        return StrategyVersion(row[0], row[1], row[2], row[3], bool(row[4]), bool(row[5]))

    def admit_paper(self, strategy_id: str, version: str, recorded_at: datetime) -> StrategyVersion:
        current = self.get(strategy_id, version)
        if current.status not in {"RESEARCH", "PAUSED"}:
            raise PermissionError("只有研究或暂停版本可以进入PAPER")
        with sqlite3.connect(self.database) as db:
            db.execute(
                "UPDATE strategy_versions SET status=?, paper_trading=1, live_permission=0 "
                "WHERE strategy_id=? AND version=?",
                ("PAPER", strategy_id, version),
            )
            db.execute(
                "INSERT INTO strategy_events(strategy_id,version,event_type,reason,recorded_at) VALUES(?,?,?,?,?)",
                (strategy_id, version, "PAPER_ADMITTED", "objective_criteria",
                 recorded_at.astimezone(timezone.utc).isoformat()),
            )
        return self.get(strategy_id, version)

    def monitor(self, strategy_id: str, version: str, *, recent_sharpe: float,
                baseline_sharpe: float, recent_drawdown: float, max_drawdown: float,
                recorded_at: datetime) -> StrategyVersion:
        flags = flag_deterioration(
            recent_sharpe=recent_sharpe, baseline_sharpe=baseline_sharpe,
            recent_drawdown=recent_drawdown, max_drawdown=max_drawdown,
        )
        if not flags:
            return self.get(strategy_id, version)
        action = "ROLLED_BACK" if "DRAWDOWN_INVALIDATION" in flags else "PAUSED"
        with sqlite3.connect(self.database) as db:
            db.execute(
                "UPDATE strategy_versions SET status=?, paper_trading=0 WHERE strategy_id=? AND version=?",
                (action, strategy_id, version),
            )
            db.execute(
                "INSERT INTO strategy_events(strategy_id,version,event_type,reason,recorded_at) VALUES(?,?,?,?,?)",
                (strategy_id, version, action, ",".join(flags),
                 recorded_at.astimezone(timezone.utc).isoformat()),
            )
        return self.get(strategy_id, version)

    def promote_or_retire(self, strategy_id: str, version: str, *, promote: bool,
                          recorded_at: datetime) -> StrategyVersion:
        current = self.get(strategy_id, version)
        if current.live_permission:
            raise PermissionError("生命周期模块不得持有实盘权限")
        status = "PROMOTED_PAPER" if promote else "RETIRED"
        with sqlite3.connect(self.database) as db:
            db.execute(
                "UPDATE strategy_versions SET status=?, paper_trading=?, live_permission=0 "
                "WHERE strategy_id=? AND version=?",
                (status, 1 if promote else 0, strategy_id, version),
            )
            db.execute(
                "INSERT INTO strategy_events(strategy_id,version,event_type,reason,recorded_at) VALUES(?,?,?,?,?)",
                (strategy_id, version, status, "lifecycle_review",
                 recorded_at.astimezone(timezone.utc).isoformat()),
            )
        return self.get(strategy_id, version)

    def grant_live(self, *_args, **_kwargs):
        if LIVE_PERMISSION:
            raise RuntimeError("live permission constant corrupted")
        raise PermissionError("实盘授权和风险限额提升必须人工批准")

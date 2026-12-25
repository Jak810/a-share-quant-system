"""Append-only experiment inventory for research-family completeness.

This local SQLite registry makes recorded experiment rows immutable and seals a
family against subsequent inserts. It does not prove that an upstream research
runner submitted every trial; production completeness still requires runner
integration, independent audit and an external signer.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path


_HEX = re.compile(r"^[0-9a-f]{64}$")


def _identifier(value: object, name: str) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > 256
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError(f"{name}必须为规范化非空字符串")
    return value


def _digest(value: object, name: str) -> str:
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ValueError(f"{name}必须为64位小写SHA-256")
    return value


def _timestamp(value: object, name: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}必须为带时区时间")
    return value.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class ExperimentInventoryEntry:
    family_id: str
    experiment_id: str
    outcome: str
    configuration_sha256: str
    artifact_sha256: str
    evidence_sha256: str
    started_at: datetime
    finished_at: datetime

    def __post_init__(self) -> None:
        _identifier(self.family_id, "family_id")
        _identifier(self.experiment_id, "experiment_id")
        if self.outcome not in ("SUCCEEDED", "FAILED", "ABANDONED", "EXCLUDED"):
            raise ValueError("outcome无效")
        for name in ("configuration_sha256", "artifact_sha256", "evidence_sha256"):
            _digest(getattr(self, name), name)
        start, finish = _timestamp(self.started_at, "started_at"), _timestamp(self.finished_at, "finished_at")
        if finish < start:
            raise ValueError("finished_at不得早于started_at")

    def canonical_record(self) -> dict[str, str]:
        return {
            "family_id": self.family_id,
            "experiment_id": self.experiment_id,
            "outcome": self.outcome,
            "configuration_sha256": self.configuration_sha256,
            "artifact_sha256": self.artifact_sha256,
            "evidence_sha256": self.evidence_sha256,
            "started_at": _timestamp(self.started_at, "started_at"),
            "finished_at": _timestamp(self.finished_at, "finished_at"),
        }


@dataclass(frozen=True)
class SealedExperimentInventory:
    family_id: str
    inventory_sha256: str
    experiment_count: int
    sealed_at: str


class AppendOnlyExperimentRegistry:
    """SQLite reference registry; sealing is atomic and blocks later additions."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("timeout必须为有限正数")
        try:
            normalized_timeout = float(timeout)
        except (OverflowError, TypeError, ValueError):
            raise ValueError("timeout必须为有限正数") from None
        if not math.isfinite(normalized_timeout) or not 0 < normalized_timeout <= 300:
            raise ValueError("timeout必须为不超过300秒的有限正数")
        self.database = str(database)
        self.timeout = normalized_timeout
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS experiment_families(
                    family_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL CHECK(state IN ('OPEN','SEALED')),
                    inventory_sha256 TEXT,
                    experiment_count INTEGER,
                    sealed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS experiment_inventory(
                    family_id TEXT NOT NULL,
                    experiment_id TEXT NOT NULL,
                    canonical_json TEXT NOT NULL,
                    PRIMARY KEY(family_id, experiment_id),
                    FOREIGN KEY(family_id) REFERENCES experiment_families(family_id)
                );
                CREATE TABLE IF NOT EXISTS experiment_active_runs(
                    experiment_id TEXT PRIMARY KEY,
                    family_id TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    context_json TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                    FOREIGN KEY(family_id) REFERENCES experiment_families(family_id)
                );
                CREATE INDEX IF NOT EXISTS experiment_active_runs_family
                    ON experiment_active_runs(family_id,started_at,experiment_id);
                CREATE TABLE IF NOT EXISTS experiment_run_events(
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    experiment_id TEXT NOT NULL,
                    family_id TEXT NOT NULL,
                    action TEXT NOT NULL CHECK(action IN ('STARTED','COMPLETED','CANCELLED_BEFORE_START')),
                    context_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS experiment_run_events_no_update
                    BEFORE UPDATE ON experiment_run_events
                    BEGIN SELECT RAISE(ABORT,'experiment run events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS experiment_run_events_no_delete
                    BEFORE DELETE ON experiment_run_events
                    BEGIN SELECT RAISE(ABORT,'experiment run events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS sealed_family_no_inventory_insert
                BEFORE INSERT ON experiment_inventory
                WHEN (SELECT state FROM experiment_families WHERE family_id=NEW.family_id)='SEALED'
                BEGIN SELECT RAISE(ABORT,'sealed experiment family rejects inventory inserts'); END;
                CREATE TRIGGER IF NOT EXISTS experiment_inventory_no_update
                BEFORE UPDATE ON experiment_inventory
                BEGIN SELECT RAISE(ABORT,'experiment inventory is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS experiment_inventory_no_delete
                BEFORE DELETE ON experiment_inventory
                BEGIN SELECT RAISE(ABORT,'experiment inventory is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS sealed_family_no_update
                BEFORE UPDATE ON experiment_families WHEN OLD.state='SEALED'
                BEGIN SELECT RAISE(ABORT,'sealed experiment family is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS sealed_family_no_delete
                BEFORE DELETE ON experiment_families WHEN OLD.state='SEALED'
                BEGIN SELECT RAISE(ABORT,'sealed experiment family is immutable'); END;
            """)
            active_columns = {row[1] for row in db.execute("PRAGMA table_info(experiment_active_runs)")}
            if "active" not in active_columns:
                db.execute(
                    "ALTER TABLE experiment_active_runs ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))"
                )
            db.executescript("""
                CREATE TRIGGER IF NOT EXISTS experiment_active_runs_no_delete
                    BEFORE DELETE ON experiment_active_runs
                    BEGIN SELECT RAISE(ABORT,'experiment active-run history is retained'); END;
                CREATE TRIGGER IF NOT EXISTS experiment_active_runs_identity_no_update
                    BEFORE UPDATE OF experiment_id,family_id,started_at,context_json ON experiment_active_runs
                    BEGIN SELECT RAISE(ABORT,'experiment active-run identity is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS experiment_active_runs_transition_only
                    BEFORE UPDATE OF active ON experiment_active_runs
                    WHEN NOT (OLD.active=1 AND NEW.active=0
                      AND EXISTS(
                        SELECT 1 FROM experiment_run_events e
                        WHERE e.experiment_id=OLD.experiment_id
                          AND e.family_id=OLD.family_id
                          AND e.action IN ('COMPLETED','CANCELLED_BEFORE_START')
                      ))
                    BEGIN SELECT RAISE(ABORT,'active-run closure requires an append-only completion event'); END;
            """)

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return db

    def begin_run(
        self, family_id: str, experiment_id: str, *, started_at: datetime,
        context: dict | None = None,
    ) -> bool:
        """Atomically acquire an active-run slot that prevents family sealing."""
        family = _identifier(family_id, "family_id")
        eid = _identifier(experiment_id, "experiment_id")
        stamp = _timestamp(started_at, "started_at")
        if context is None:
            context_value = {}
        elif isinstance(context, dict):
            context_value = dict(context)
        else:
            raise ValueError("context必须为dict")
        try:
            context_json = json.dumps(
                context_value, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("context必须为有限JSON对象") from exc
        if len(context_json) > 4096:
            raise ValueError("context超过长度限制")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO experiment_families(family_id,state) VALUES(?, 'OPEN')",
                (family,),
            )
            state = db.execute(
                "SELECT state FROM experiment_families WHERE family_id=?",
                (family,),
            ).fetchone()[0]
            if state != "OPEN":
                raise PermissionError("实验族已封存，拒绝获取运行租约")
            if db.execute(
                "SELECT 1 FROM experiment_inventory WHERE family_id=? AND experiment_id=?",
                (family, eid),
            ).fetchone():
                raise ValueError("实验ID已完成登记，不得重新启动")
            prior = db.execute(
                "SELECT family_id,started_at,context_json,active FROM experiment_active_runs WHERE experiment_id=?",
                (eid,),
            ).fetchone()
            if prior is not None:
                if prior[3] != 1:
                    raise PermissionError("实验运行租约已关闭，不得重新启动")
                if tuple(prior[:3]) != (family, stamp, context_json):
                    raise PermissionError("实验运行租约幂等冲突")
                db.commit()
                return False
            db.execute(
                "INSERT INTO experiment_active_runs(experiment_id,family_id,started_at,context_json,active) VALUES(?,?,?,?,1)",
                (eid, family, stamp, context_json),
            )
            db.execute(
                "INSERT INTO experiment_run_events(experiment_id,family_id,action,context_json,created_at) VALUES(?,?,'STARTED',?,?)",
                (eid, family, context_json, stamp),
            )
            db.commit()
        return True

    def complete_run(self, entry: ExperimentInventoryEntry) -> str:
        """Insert the immutable result and release its active slot atomically."""
        if not isinstance(entry, ExperimentInventoryEntry):
            raise ValueError("entry类型无效")
        family = entry.family_id
        eid = entry.experiment_id
        payload = json.dumps(
            entry.canonical_record(), sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        finished_at = _timestamp(entry.finished_at, "finished_at")
        with closing(self._connect()) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO experiment_families(family_id,state) VALUES(?, 'OPEN')",
                (family,),
            )
            state = db.execute(
                "SELECT state FROM experiment_families WHERE family_id=?",
                (family,),
            ).fetchone()[0]
            active = db.execute(
                "SELECT family_id,started_at,context_json,active FROM experiment_active_runs WHERE experiment_id=?",
                (eid,),
            ).fetchone()
            if active is not None and active["family_id"] != family:
                raise PermissionError("活动实验租约与结果实验族不匹配")
            if active is not None and active["started_at"] != _timestamp(entry.started_at, "started_at"):
                raise PermissionError("实验结果开始时间与活动租约不匹配")
            if active is not None and active["active"] != 1 and db.execute(
                    "SELECT 1 FROM experiment_inventory WHERE family_id=? AND experiment_id=?",
                    (family, eid),
            ).fetchone() is None:
                raise PermissionError("实验运行租约已关闭，不能追加结果")
            existing = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE family_id=? AND experiment_id=?",
                (family, eid),
            ).fetchone()
            if existing is not None:
                if existing[0] != payload:
                    raise PermissionError("实验ID已登记且内容不一致")
                if active is not None and active["active"] == 1:
                    if state != "OPEN":
                        raise PermissionError("封存实验族存在未关闭活动租约")
                    db.execute(
                        "INSERT INTO experiment_run_events(experiment_id,family_id,action,context_json,created_at) VALUES(?,?,'COMPLETED',?,?)",
                        (eid, family, active["context_json"], finished_at),
                    )
                    db.execute("UPDATE experiment_active_runs SET active=0 WHERE experiment_id=?", (eid,))
                db.commit()
                return digest
            if state != "OPEN":
                raise PermissionError("实验族已封存，禁止追加")
            db.execute(
                "INSERT INTO experiment_inventory VALUES(?,?,?)",
                (family, eid, payload),
            )
            if active is not None and active["active"] == 1:
                db.execute(
                    "INSERT INTO experiment_run_events(experiment_id,family_id,action,context_json,created_at) VALUES(?,?,'COMPLETED',?,?)",
                    (eid, family, active["context_json"], finished_at),
                )
                db.execute("UPDATE experiment_active_runs SET active=0 WHERE experiment_id=?", (eid,))
            db.commit()
        return digest

    def register(self, entry: ExperimentInventoryEntry) -> str:
        """Compatibility alias for recording an immutable completed inventory row."""
        return self.complete_run(entry)

    def list_active_runs(self, family_id: str | None = None) -> tuple[dict, ...]:
        if family_id is not None:
            family_id = _identifier(family_id, "family_id")
        with closing(self._connect()) as db:
            if family_id is None:
                rows = db.execute(
                    "SELECT experiment_id,family_id,started_at,context_json FROM experiment_active_runs WHERE active=1 ORDER BY started_at,experiment_id"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT experiment_id,family_id,started_at,context_json FROM experiment_active_runs WHERE family_id=? AND active=1 ORDER BY started_at,experiment_id",
                    (family_id,),
                ).fetchall()
        return tuple({
            "experiment_id": row[0], "family_id": row[1],
            "started_at": row[2], "context": json.loads(row[3]),
        } for row in rows)

    def cancel_run(
        self, experiment_id: str, *, family_id: str,
        confirmed_not_running: bool,
    ) -> bool:
        """Release a pre-result slot only after an external liveness authority confirms exit."""
        eid = _identifier(experiment_id, "experiment_id")
        family = _identifier(family_id, "family_id")
        if confirmed_not_running is not True:
            raise PermissionError("释放活动实验租约必须由外部权威确认进程已停止")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT context_json FROM experiment_active_runs WHERE experiment_id=? AND family_id=? AND active=1",
                (eid, family),
            ).fetchone()
            if row is None:
                db.commit()
                return False
            db.execute(
                "INSERT INTO experiment_run_events(experiment_id,family_id,action,context_json,created_at) VALUES(?,?,'CANCELLED_BEFORE_START',?,CURRENT_TIMESTAMP)",
                (eid, family, row[0]),
            )
            db.execute(
                "UPDATE experiment_active_runs SET active=0 WHERE experiment_id=? AND family_id=?",
                (eid, family),
            )
            db.commit()
        return True

    def run_events(self, experiment_id: str) -> tuple[dict, ...]:
        eid = _identifier(experiment_id, "experiment_id")
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT family_id,action,context_json,created_at FROM experiment_run_events WHERE experiment_id=? ORDER BY event_id",
                (eid,),
            ).fetchall()
        return tuple({
            "family_id": row[0], "action": row[1],
            "context": json.loads(row[2]), "created_at": row[3],
        } for row in rows)

    def seal(self, family_id: str, *, now: datetime, minimum_experiments: int = 1) -> SealedExperimentInventory:
        family_id = _identifier(family_id, "family_id")
        sealed_at = _timestamp(now, "now")
        if isinstance(minimum_experiments, bool) or not isinstance(minimum_experiments, int) or minimum_experiments < 1:
            raise ValueError("minimum_experiments必须为正整数")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            family = db.execute("SELECT state FROM experiment_families WHERE family_id=?", (family_id,)).fetchone()
            if family is None:
                raise KeyError("实验族不存在")
            if family[0] != "OPEN":
                raise PermissionError("实验族已封存")
            active_count = db.execute(
                "SELECT COUNT(*) FROM experiment_active_runs WHERE family_id=? AND active=1",
                (family_id,),
            ).fetchone()[0]
            if active_count:
                raise PermissionError("实验族仍有活跃运行，拒绝封存")
            rows = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE family_id=? ORDER BY experiment_id",
                (family_id,),
            ).fetchall()
            if len(rows) < minimum_experiments:
                raise PermissionError("实验数量未达到封存门槛")
            canonical = json.dumps([json.loads(row[0]) for row in rows], sort_keys=True,
                                   separators=(",", ":"), ensure_ascii=False, allow_nan=False)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            db.execute(
                "UPDATE experiment_families SET state='SEALED', inventory_sha256=?, experiment_count=?, sealed_at=? WHERE family_id=?",
                (digest, len(rows), sealed_at, family_id),
            )
            db.commit()
        return SealedExperimentInventory(family_id, digest, len(rows), sealed_at)

    def is_sealed(self, family_id: str) -> bool:
        """Return whether a family is sealed; verify the digest before trusting SEALED."""
        family_id = _identifier(family_id, "family_id")
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT state FROM experiment_families WHERE family_id=?",
                (family_id,),
            ).fetchone()
        if row is None or row[0] == "OPEN":
            return False
        if row[0] != "SEALED":
            raise RuntimeError("实验族状态无效")
        self.get_sealed(family_id)
        return True

    def get_sealed(self, family_id: str) -> SealedExperimentInventory:
        family_id = _identifier(family_id, "family_id")
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT state,inventory_sha256,experiment_count,sealed_at FROM experiment_families WHERE family_id=?",
                (family_id,),
            ).fetchone()
            if row is None or row[0] != "SEALED":
                raise PermissionError("实验族尚未封存")
            records = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE family_id=? ORDER BY experiment_id",
                (family_id,),
            ).fetchall()
        canonical = json.dumps([json.loads(item[0]) for item in records], sort_keys=True,
                               separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if actual != row[1] or len(records) != row[2]:
            raise RuntimeError("实验清单完整性校验失败")
        return SealedExperimentInventory(family_id, actual, len(records), row[3])

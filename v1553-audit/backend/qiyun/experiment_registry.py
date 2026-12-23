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

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return db

    def register(self, entry: ExperimentInventoryEntry) -> str:
        if not isinstance(entry, ExperimentInventoryEntry):
            raise ValueError("entry类型无效")
        payload = json.dumps(entry.canonical_record(), sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO experiment_families(family_id,state) VALUES(?, 'OPEN')",
                       (entry.family_id,))
            family = db.execute("SELECT state FROM experiment_families WHERE family_id=?",
                                (entry.family_id,)).fetchone()
            if family[0] != "OPEN":
                raise PermissionError("实验族已封存，禁止追加")
            existing = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE family_id=? AND experiment_id=?",
                (entry.family_id, entry.experiment_id),
            ).fetchone()
            if existing is not None:
                if existing[0] != payload:
                    raise PermissionError("实验ID已登记且内容不一致")
                db.commit()
                return digest
            db.execute("INSERT INTO experiment_inventory VALUES(?,?,?)",
                       (entry.family_id, entry.experiment_id, payload))
            db.commit()
        return digest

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

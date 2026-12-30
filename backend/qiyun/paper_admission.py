"""Versioned PAPER admission. Live trading permission remains a separate human gate.

Strategies that meet the published objective criteria may enter paper trading
without per-experiment human approval. This module never grants real-money
authority, never raises live capital, and never raises live risk budgets.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .research_governance import RankedCandidate, ResearchCandidate


LIVE_PERMISSION = False


@dataclass(frozen=True)
class PaperAdmissionCriteria:
    criteria_id: str
    version: str
    false_discovery_rate: float
    max_pbo: float
    max_drawdown: float
    min_observations: int
    min_oos_sharpe: float
    content_sha256: str


def load_paper_admission_criteria(path: str | Path) -> PaperAdmissionCriteria:
    raw_bytes = Path(path).read_bytes()
    payload = json.loads(raw_bytes.decode("utf-8"))
    required = {
        "schema_version", "criteria_id", "version", "status",
        "false_discovery_rate", "max_pbo", "max_drawdown", "min_observations",
        "min_oos_sharpe", "require_point_in_time", "require_survivorship_free",
        "require_multiple_testing", "notes",
    }
    if set(payload) != required or payload.get("schema_version") != 1:
        raise ValueError("PAPER准入标准文件字段不完整或版本不受支持")
    if payload.get("status") != "paper_active":
        raise ValueError("PAPER准入标准未处于paper_active状态")
    return PaperAdmissionCriteria(
        payload["criteria_id"], payload["version"],
        float(payload["false_discovery_rate"]), float(payload["max_pbo"]),
        float(payload["max_drawdown"]), int(payload["min_observations"]),
        float(payload["min_oos_sharpe"]), sha256(raw_bytes).hexdigest(),
    )


def evaluate_paper_admission(
    candidate: ResearchCandidate, ranking: RankedCandidate, criteria: PaperAdmissionCriteria,
) -> tuple[bool, tuple[str, ...]]:
    blockers = []
    if ranking.candidate_id != candidate.candidate_id or not ranking.eligible:
        blockers.append("RANKING_NOT_ELIGIBLE")
    if ranking.executable:
        blockers.append("RANKING_MUST_NOT_CLAIM_LIVE_EXECUTION")
    if candidate.pbo > criteria.max_pbo:
        blockers.append("PBO_TOO_HIGH")
    if candidate.max_drawdown > criteria.max_drawdown:
        blockers.append("DRAWDOWN_LIMIT")
    if candidate.observations < criteria.min_observations:
        blockers.append("INSUFFICIENT_OBSERVATIONS")
    if candidate.oos_sharpe <= criteria.min_oos_sharpe:
        blockers.append("NON_POSITIVE_OOS_SHARPE")
    if not candidate.point_in_time:
        blockers.append("POINT_IN_TIME_UNVERIFIED")
    if not candidate.survivorship_free or not candidate.includes_delisted:
        blockers.append("SURVIVORSHIP_BIAS_UNCONTROLLED")
    return (not blockers, tuple(blockers))


class PaperAdmissionRegistry:
    def __init__(self, database: str | Path):
        raw = str(database)
        if raw == ":memory:" or raw.startswith("file:"):
            raise ValueError("PAPER准入记录必须持久化")
        self.database = str(Path(database).expanduser().resolve())
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_admissions(
                candidate_id TEXT PRIMARY KEY, version TEXT NOT NULL,
                criteria_id TEXT NOT NULL, criteria_version TEXT NOT NULL,
                criteria_sha256 TEXT NOT NULL, admitted_at TEXT NOT NULL,
                paper_trading INTEGER NOT NULL, live_permission INTEGER NOT NULL)""")

    def admit_paper(
        self, candidate: ResearchCandidate, ranking: RankedCandidate,
        criteria: PaperAdmissionCriteria, *, now: datetime,
    ) -> dict:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("准入时间必须带时区")
        passed, blockers = evaluate_paper_admission(candidate, ranking, criteria)
        if not passed:
            raise PermissionError("未达到版本化PAPER准入标准:" + ",".join(blockers))
        with sqlite3.connect(self.database) as db:
            db.execute(
                """INSERT OR REPLACE INTO paper_admissions(
                    candidate_id,version,criteria_id,criteria_version,criteria_sha256,
                    admitted_at,paper_trading,live_permission)
                   VALUES(?,?,?,?,?,?,1,0)""",
                (candidate.candidate_id, candidate.version, criteria.criteria_id,
                 criteria.version, criteria.content_sha256,
                 now.astimezone(timezone.utc).isoformat()),
            )
        return {
            "candidate_id": candidate.candidate_id,
            "paper_trading": True,
            "live_permission": LIVE_PERMISSION,
            "criteria_sha256": criteria.content_sha256,
        }

    def grant_live_permission(self, *_args, **_kwargs):
        raise PermissionError("实盘交易权限、实盘资金和实盘风险预算必须人工授权，研究/PAPER流程不得授予")

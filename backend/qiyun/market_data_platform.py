"""Research market-data platform built on the existing ingest, store and quality tools.

This layer versions snapshots, scores quality, records provenance and detects
coverage/conflict problems. It does not certify vendor truth or provide a
licensed real-time feed. Missing official calendars or vendor accounts remain
external dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Sequence

from .data_ingest import OHLCVBar
from .data_quality import DatasetQualityEvidence, audit_market_bars
from .dataset_provenance import SignedDatasetManifest
from .market import session_of
from .quality import audit_coverage, reconcile_sources


SUPPORTED_UNIVERSE = ("SSE_A", "SZSE_A", "BSE_A", "ETF")
SESSION_PHASES = (
    "opening_auction", "auction_freeze", "morning_continuous",
    "lunch_break", "afternoon_continuous", "closing_auction", "closed",
)
CORPORATE_ACTION_TYPES = (
    "CASH_DIVIDEND", "SPLIT", "REVERSE_SPLIT", "BONUS_SHARES",
    "RIGHTS", "MERGER", "DELISTING",
)


@dataclass(frozen=True)
class SnapshotRecord:
    snapshot_id: str
    version: int
    dataset_sha256: str
    source: str
    as_of: datetime
    quality_score: float
    quality_blockers: tuple[str, ...]
    provenance_sha256: str | None
    reproducible: bool


def classify_session(timestamp: datetime) -> str:
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("行情时间必须带时区")
    return session_of(timestamp)


def quality_score(evidence: DatasetQualityEvidence) -> float:
    penalties = (
        evidence.missing_ratio,
        evidence.duplicate_observation_count / max(evidence.observation_count, 1),
        evidence.invalid_price_volume_count / max(evidence.observation_count, 1),
        0.0 if evidence.source_lineage_verified else 0.25,
        0.0 if evidence.trading_calendar_verified else 0.25,
        0.0 if evidence.corporate_actions_point_in_time else 0.25,
    )
    score = max(0.0, 1.0 - sum(penalties))
    return round(score, 6)


class MarketDataPlatform:
    """Versioned snapshot registry over existing quality and provenance contracts."""

    def __init__(self, database: str | Path):
        raw = str(database)
        if raw == ":memory:" or raw.startswith("file:"):
            raise ValueError("行情快照必须持久化到明确的SQLite文件")
        self.database = str(Path(raw).expanduser().resolve())
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS market_snapshots(
                snapshot_id TEXT PRIMARY KEY, version INTEGER NOT NULL,
                dataset_sha256 TEXT NOT NULL, source TEXT NOT NULL,
                as_of TEXT NOT NULL, quality_score REAL NOT NULL,
                quality_blockers TEXT NOT NULL, provenance_sha256 TEXT,
                payload_sha256 TEXT NOT NULL)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS market_snapshots_no_update
                BEFORE UPDATE ON market_snapshots
                BEGIN SELECT RAISE(ABORT,'market snapshots are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS market_snapshots_no_delete
                BEFORE DELETE ON market_snapshots
                BEGIN SELECT RAISE(ABORT,'market snapshots are immutable'); END""")

    def register_snapshot(
        self, *, snapshot_id: str, bars: Sequence[OHLCVBar],
        expected_observations: Sequence[tuple[str, date]],
        source: str, as_of: datetime,
        source_lineage_verified: bool,
        corporate_actions_point_in_time: bool,
        trading_calendar_verified: bool,
        future_available_at_count: int,
        provenance: SignedDatasetManifest | None = None,
        peer_bars: Sequence[OHLCVBar] | None = None,
        peer_source: str | None = None,
    ) -> SnapshotRecord:
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise ValueError("快照时点必须带时区")
        evidence = audit_market_bars(
            bars, expected_observations=expected_observations,
            source_lineage_verified=source_lineage_verified,
            corporate_actions_point_in_time=corporate_actions_point_in_time,
            trading_calendar_verified=trading_calendar_verified,
            future_available_at_count=future_available_at_count,
        )
        coverage = audit_coverage(
            bars, sorted({bar.code for bar in bars}),
            sorted({day.isoformat() for _, day in expected_observations}),
            source,
        )
        blockers = list(evidence.blockers)
        if not coverage.complete:
            blockers.append("COVERAGE_INCOMPLETE")
        if peer_bars is not None:
            if not peer_source:
                raise ValueError("双源对账必须提供对照来源")
            recon = reconcile_sources(bars, peer_bars, source, peer_source)
            if not recon.matched:
                blockers.append("SOURCE_CONFLICT")
        if provenance is not None and provenance.dataset_sha256 != evidence.dataset_sha256:
            blockers.append("PROVENANCE_HASH_MISMATCH")
        score = quality_score(evidence)
        payload = {
            "snapshot_id": snapshot_id, "dataset_sha256": evidence.dataset_sha256,
            "source": source, "as_of": as_of.astimezone(timezone.utc).isoformat(),
            "quality_score": score, "blockers": blockers,
        }
        digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with sqlite3.connect(self.database) as db:
            prior = db.execute(
                "SELECT COALESCE(MAX(version),0) FROM market_snapshots WHERE snapshot_id LIKE ?",
                (snapshot_id.split("@")[0] + "%",),
            ).fetchone()[0]
            version = int(prior) + 1
            db.execute(
                """INSERT INTO market_snapshots(
                    snapshot_id,version,dataset_sha256,source,as_of,quality_score,
                    quality_blockers,provenance_sha256,payload_sha256)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (f"{snapshot_id}@{version}", version, evidence.dataset_sha256, source,
                 as_of.astimezone(timezone.utc).isoformat(), score,
                 json.dumps(blockers, ensure_ascii=False),
                 None if provenance is None else provenance.manifest_sha256, digest),
            )
        return SnapshotRecord(
            f"{snapshot_id}@{version}", version, evidence.dataset_sha256, source,
            as_of, score, tuple(blockers),
            None if provenance is None else provenance.manifest_sha256,
            reproducible=True,
        )

    def get_snapshot(self, snapshot_id: str) -> SnapshotRecord:
        with sqlite3.connect(self.database) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM market_snapshots WHERE snapshot_id=?", (snapshot_id,)
            ).fetchone()
        if row is None:
            raise KeyError("行情快照不存在")
        return SnapshotRecord(
            row["snapshot_id"], row["version"], row["dataset_sha256"], row["source"],
            datetime.fromisoformat(row["as_of"]), row["quality_score"],
            tuple(json.loads(row["quality_blockers"])), row["provenance_sha256"], True,
        )

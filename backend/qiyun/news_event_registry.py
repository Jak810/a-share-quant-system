"""Provenance-first registry for global news and policy event evidence.

This is an ingestion/point-in-time evidence foundation, not a crawler, NLP
classifier, licensed news feed, investment signal generator, or order system.
Raw article text is intentionally not persisted; source licensing determines
what may be retained or redistributed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Mapping, Sequence
from math import isfinite


def _text(value: object, field: str, limit: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{field}不能为空且长度不得超过{limit}")
    return value.strip()


def _time(value: object, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field}必须为带时区的datetime")
    return value.astimezone(timezone.utc).isoformat()


def _hash(value: object, field: str) -> str:
    value = _text(value, field, 64).lower()
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{field}必须为64位SHA-256")
    return value


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


@dataclass(frozen=True)
class NewsArticle:
    article_id: str
    story_id: str
    source_id: str
    external_id: str
    url: str
    title: str
    language: str
    published_at: str
    retrieved_at: str
    content_sha256: str
    license_policy: str


@dataclass(frozen=True)
class NewsEvent:
    event_id: str
    event_type: str
    direction: int
    impact_strength: float
    confidence: float
    novelty: float
    uncertainty: float
    a_share_relevance: float
    available_at: str
    evidence_article_ids: tuple[str, ...]
    affected_instruments: tuple[str, ...]
    executable: bool = False


class GlobalNewsEventRegistry:
    """Append-only source/article/event registry with point-in-time queries."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0, future_tolerance_seconds: int = 5):
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout必须为正数")
        if isinstance(future_tolerance_seconds, bool) or not isinstance(future_tolerance_seconds, int) or future_tolerance_seconds < 0:
            raise ValueError("future_tolerance_seconds必须为非负整数")
        self.database, self.timeout = str(database), float(timeout)
        self.future_tolerance_seconds = future_tolerance_seconds
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._session() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS news_sources(
                    source_id TEXT PRIMARY KEY, domain TEXT NOT NULL, region TEXT NOT NULL,
                    trust_tier TEXT NOT NULL CHECK(trust_tier IN ('OFFICIAL','VERIFIED_MEDIA','AGGREGATOR','UNVERIFIED')),
                    license_policy TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS news_stories(
                    story_id TEXT PRIMARY KEY, content_sha256 TEXT NOT NULL UNIQUE,
                    first_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS news_articles(
                    article_id TEXT PRIMARY KEY, story_id TEXT NOT NULL REFERENCES news_stories(story_id),
                    source_id TEXT NOT NULL REFERENCES news_sources(source_id), external_id TEXT NOT NULL,
                    url TEXT NOT NULL, title TEXT NOT NULL, language TEXT NOT NULL,
                    published_at TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL, license_policy TEXT NOT NULL,
                    UNIQUE(source_id,external_id)
                );
                CREATE TABLE IF NOT EXISTS news_events(
                    event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL,
                    direction INTEGER NOT NULL CHECK(direction IN (-1,0,1)),
                    impact_strength REAL NOT NULL CHECK(impact_strength BETWEEN 0 AND 1),
                    confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
                    novelty REAL NOT NULL CHECK(novelty BETWEEN 0 AND 1),
                    uncertainty REAL NOT NULL CHECK(uncertainty BETWEEN 0 AND 1),
                    a_share_relevance REAL NOT NULL CHECK(a_share_relevance BETWEEN 0 AND 1),
                    available_at TEXT NOT NULL, analyzed_at TEXT NOT NULL,
                    evidence_article_ids TEXT NOT NULL, affected_instruments TEXT NOT NULL,
                    analyst_id TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS news_event_audit(
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,
                    action TEXT NOT NULL, actor_id TEXT NOT NULL, payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS news_articles_no_update BEFORE UPDATE ON news_articles
                BEGIN SELECT RAISE(ABORT,'news articles are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS news_articles_no_delete BEFORE DELETE ON news_articles
                BEGIN SELECT RAISE(ABORT,'news articles are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS news_events_no_update BEFORE UPDATE ON news_events
                BEGIN SELECT RAISE(ABORT,'news events are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS news_events_no_delete BEFORE DELETE ON news_events
                BEGIN SELECT RAISE(ABORT,'news events are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS news_event_audit_no_update BEFORE UPDATE ON news_event_audit
                BEGIN SELECT RAISE(ABORT,'news event audit is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS news_event_audit_no_delete BEFORE DELETE ON news_event_audit
                BEGIN SELECT RAISE(ABORT,'news event audit is append-only'); END;
            """)

    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return _DBSession(db)

    def register_source(self, *, source_id: str, domain: str, region: str,
                        trust_tier: str, license_policy: str, enabled: bool,
                        registered_at: datetime) -> None:
        sid, domain = _text(source_id, "source_id", 128), _text(domain, "domain", 256).lower()
        region, license_policy = _text(region, "region", 128), _text(license_policy, "license_policy", 256)
        if trust_tier not in {"OFFICIAL", "VERIFIED_MEDIA", "AGGREGATOR", "UNVERIFIED"}:
            raise ValueError("trust_tier无效")
        if type(enabled) is not bool:
            raise ValueError("enabled必须为bool")
        now = _time(registered_at, "registered_at")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM news_sources WHERE source_id=?", (sid,)).fetchone()
            expected = (domain, region, trust_tier, license_policy, int(enabled))
            if prior:
                actual = tuple(prior[k] for k in ("domain", "region", "trust_tier", "license_policy", "enabled"))
                if expected != actual:
                    db.rollback(); raise ValueError("source_id已注册为不同来源配置")
                db.commit(); return
            db.execute("INSERT INTO news_sources(source_id,domain,region,trust_tier,license_policy,enabled,created_at) VALUES(?,?,?,?,?,?,?)",
                       (sid, domain, region, trust_tier, license_policy, int(enabled), now))
            db.commit()

    def ingest_article(self, *, source_id: str, external_id: str, url: str,
                       title: str, language: str, published_at: datetime,
                       retrieved_at: datetime, content_sha256: str) -> NewsArticle:
        sid, ext = _text(source_id, "source_id", 128), _text(external_id, "external_id", 256)
        url, title = _text(url, "url", 2048), _text(title, "title", 1024)
        language, digest = _text(language, "language", 32), _hash(content_sha256, "content_sha256")
        if not url.startswith("https://"):
            raise ValueError("新闻URL必须为HTTPS")
        published, retrieved = _time(published_at, "published_at"), _time(retrieved_at, "retrieved_at")
        from datetime import timedelta
        if published_at.astimezone(timezone.utc) > retrieved_at.astimezone(timezone.utc) + timedelta(seconds=self.future_tolerance_seconds):
            raise ValueError("新闻发布时间晚于采集时间，拒绝未来信息")
        aid = sha256(f"{sid}|{ext}".encode()).hexdigest()
        story = sha256(f"story|{digest}".encode()).hexdigest()
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            source = db.execute("SELECT * FROM news_sources WHERE source_id=?", (sid,)).fetchone()
            if source is None or not source["enabled"]:
                db.rollback(); raise PermissionError("新闻来源不存在或未启用")
            prior = db.execute("SELECT * FROM news_articles WHERE source_id=? AND external_id=?", (sid, ext)).fetchone()
            if prior:
                same = (prior["url"], prior["title"], prior["published_at"], prior["retrieved_at"], prior["content_sha256"]) == (url, title, published, retrieved, digest)
                if not same:
                    db.rollback(); raise ValueError("同一来源文章ID内容冲突")
                db.commit(); return self._article(prior)
            story_row = db.execute("SELECT * FROM news_stories WHERE content_sha256=?", (digest,)).fetchone()
            if story_row is None:
                db.execute("INSERT INTO news_stories(story_id,content_sha256,first_seen_at) VALUES(?,?,?)", (story, digest, retrieved))
            else:
                story = story_row["story_id"]
            db.execute("INSERT INTO news_articles(article_id,story_id,source_id,external_id,url,title,language,published_at,retrieved_at,content_sha256,license_policy) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (aid, story, sid, ext, url, title, language, published, retrieved, digest, source["license_policy"]))
            db.commit()
        return self.get_article(aid)

    @staticmethod
    def _article(row):
        return NewsArticle(row["article_id"], row["story_id"], row["source_id"], row["external_id"],
            row["url"], row["title"], row["language"], row["published_at"], row["retrieved_at"],
            row["content_sha256"], row["license_policy"])

    def get_article(self, article_id: str) -> NewsArticle:
        aid = _text(article_id, "article_id", 128)
        with self._session() as db:
            row = db.execute("SELECT * FROM news_articles WHERE article_id=?", (aid,)).fetchone()
        if row is None: raise KeyError("新闻文章不存在")
        return self._article(row)

    def record_event(self, *, event_id: str, event_type: str, direction: int,
                     impact_strength: float, confidence: float, novelty: float,
                     uncertainty: float, a_share_relevance: float,
                     evidence_article_ids: Sequence[str], affected_instruments: Sequence[str],
                     analyst_id: str, analyzed_at: datetime) -> NewsEvent:
        eid, etype = _text(event_id, "event_id", 128), _text(event_type, "event_type", 128)
        actor, analyzed = _text(analyst_id, "analyst_id", 128), _time(analyzed_at, "analyzed_at")
        if isinstance(direction, bool) or not isinstance(direction, int) or direction not in {-1, 0, 1}:
            raise ValueError("direction必须为-1/0/1")
        metrics = {"impact_strength": impact_strength, "confidence": confidence, "novelty": novelty,
                   "uncertainty": uncertainty, "a_share_relevance": a_share_relevance}
        for key, value in metrics.items():
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not isfinite(value) or not 0 <= value <= 1):
                raise ValueError(f"{key}必须是有限数值且在0到1之间")
        if not isinstance(evidence_article_ids, Sequence) or isinstance(evidence_article_ids, (str, bytes)) or not evidence_article_ids:
            raise ValueError("事件必须引用至少一篇来源文章")
        if not isinstance(affected_instruments, Sequence) or isinstance(affected_instruments, (str, bytes)):
            raise ValueError("affected_instruments必须为证券代码序列")
        article_ids = tuple(dict.fromkeys(_text(x, "article_id", 128) for x in evidence_article_ids))
        instruments = tuple(dict.fromkeys(_text(x, "instrument", 64).upper() for x in affected_instruments))
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            marks = ",".join("?" for _ in article_ids)
            rows = db.execute(
                f"SELECT a.*,s.trust_tier FROM news_articles a "
                f"JOIN news_sources s ON s.source_id=a.source_id "
                f"WHERE a.article_id IN ({marks})", article_ids
            ).fetchall()
            if len(rows) != len(article_ids):
                db.rollback(); raise ValueError("事件引用了不存在的文章证据")
            trust_ceiling = {"OFFICIAL": 0.95, "VERIFIED_MEDIA": 0.80,
                             "AGGREGATOR": 0.55, "UNVERIFIED": 0.20}
            max_evidence_confidence = max(trust_ceiling[row["trust_tier"]] for row in rows)
            if float(metrics["confidence"]) > max_evidence_confidence:
                db.rollback(); raise ValueError("事件置信度超过所引用来源的最高可信等级上限")
            available = max(row["retrieved_at"] for row in rows)
            if analyzed < available:
                db.rollback(); raise ValueError("事件分析时间早于证据采集时间，存在点时泄漏")
            encoded_ids, encoded_instruments = _canonical(article_ids), _canonical(instruments)
            prior = db.execute("SELECT * FROM news_events WHERE event_id=?", (eid,)).fetchone()
            if prior:
                expected = (etype, direction, *[float(metrics[k]) for k in metrics], available, analyzed, encoded_ids, encoded_instruments, actor)
                actual = (prior["event_type"], prior["direction"], prior["impact_strength"], prior["confidence"], prior["novelty"], prior["uncertainty"], prior["a_share_relevance"], prior["available_at"], prior["analyzed_at"], prior["evidence_article_ids"], prior["affected_instruments"], prior["analyst_id"])
                if expected != actual:
                    db.rollback(); raise ValueError("event_id已用于不同事件内容")
                db.commit(); return self.get_event(eid)
            db.execute("INSERT INTO news_events(event_id,event_type,direction,impact_strength,confidence,novelty,uncertainty,a_share_relevance,available_at,analyzed_at,evidence_article_ids,affected_instruments,analyst_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (eid, etype, direction, *[float(metrics[k]) for k in metrics], available, analyzed,
                        encoded_ids, encoded_instruments, actor, analyzed))
            db.execute("INSERT INTO news_event_audit(event_id,action,actor_id,payload,created_at) VALUES(?,?,?,?,?)",
                       (eid, "EVENT_RECORDED", actor, _canonical({"event_type": etype, "evidence_article_ids": article_ids,
                        "affected_instruments": instruments, "available_at": available}), analyzed))
            db.commit()
        return self.get_event(eid)

    def get_event(self, event_id: str) -> NewsEvent:
        eid = _text(event_id, "event_id", 128)
        with self._session() as db:
            row = db.execute("SELECT * FROM news_events WHERE event_id=?", (eid,)).fetchone()
        if row is None: raise KeyError("新闻事件不存在")
        return self._event(row)

    @staticmethod
    def _event(row):
        return NewsEvent(row["event_id"], row["event_type"], row["direction"], row["impact_strength"],
            row["confidence"], row["novelty"], row["uncertainty"], row["a_share_relevance"], row["available_at"],
            tuple(json.loads(row["evidence_article_ids"])), tuple(json.loads(row["affected_instruments"])), False)

    def events_as_of(self, as_of: datetime) -> tuple[NewsEvent, ...]:
        cutoff = _time(as_of, "as_of")
        with self._session() as db:
            rows = db.execute("SELECT * FROM news_events WHERE available_at<=? ORDER BY available_at,event_id", (cutoff,)).fetchall()
        return tuple(self._event(row) for row in rows)

    def story_sources(self, story_id: str) -> tuple[str, ...]:
        sid = _text(story_id, "story_id", 128)
        with self._session() as db:
            rows = db.execute("SELECT DISTINCT source_id FROM news_articles WHERE story_id=? ORDER BY source_id", (sid,)).fetchall()
        return tuple(row[0] for row in rows)


class _DBSession:
    def __init__(self, db): self.db = db
    def __enter__(self): return self.db
    def __exit__(self, exc_type, exc, tb): self.db.close()

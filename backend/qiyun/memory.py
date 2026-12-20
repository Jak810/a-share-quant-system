"""Append-only SQLite research memory with event-id idempotency."""
from __future__ import annotations
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any


class ResearchMemory:
    """Stores research observations only; never stores credentials or places orders."""
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        self._db = sqlite3.connect(self.path)
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("""CREATE TABLE IF NOT EXISTS research_events (
            event_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            subject TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            source_refs_json TEXT NOT NULL
        )""")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_research_subject_time ON research_events(subject, created_at)")
        self._db.commit()

    def append(self, event_id: str, created_at: datetime, event_type: str,
               subject: str, payload: dict[str, Any], source_refs: tuple[str, ...]) -> bool:
        if not all(isinstance(x, str) and x.strip() for x in (event_id, event_type, subject)):
            raise ValueError("事件ID、类型和主题不能为空")
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError("记忆事件时间必须带时区")
        if not source_refs or any(not x.strip() for x in source_refs):
            raise ValueError("研究记忆必须保留来源引用")
        # JSON serialization is strict: NaN/Infinity are rejected.
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
        refs_json = json.dumps(list(dict.fromkeys(source_refs)), ensure_ascii=False)
        try:
            self._db.execute("INSERT INTO research_events VALUES (?, ?, ?, ?, ?, ?)",
                (event_id, created_at.isoformat(), event_type, subject, payload_json, refs_json))
            self._db.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def history(self, subject: str, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 1000:
            raise ValueError("limit必须在1到1000之间")
        rows = self._db.execute(
            "SELECT event_id, created_at, event_type, subject, payload_json, source_refs_json "
            "FROM research_events WHERE subject=? ORDER BY created_at DESC, event_id DESC LIMIT ?",
            (subject, limit)).fetchall()
        return [{"event_id": r[0], "created_at": r[1], "event_type": r[2],
                 "subject": r[3], "payload": json.loads(r[4]), "source_refs": json.loads(r[5])}
                for r in rows]

    def close(self) -> None:
        self._db.close()

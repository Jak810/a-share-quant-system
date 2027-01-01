"""Durable PAPER notification outbox with unique IDs and sequence catch-up."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3


class NotificationOutbox:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with sqlite3.connect(self.path) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("""CREATE TABLE IF NOT EXISTS notification_outbox (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                notification_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                kind TEXT NOT NULL,
                body TEXT NOT NULL,
                label TEXT NOT NULL)""")

    def append(self, notification_id: str, created_at: datetime, kind: str, body: str) -> int:
        if created_at.tzinfo is None:
            raise ValueError("通知时间必须带时区")
        if "SIMULATED" not in body and "PAPER" not in body:
            raise ValueError("通知必须标明SIMULATED或PAPER")
        with sqlite3.connect(self.path) as con:
            try:
                cursor = con.execute(
                    "INSERT INTO notification_outbox(notification_id, created_at, kind, body, label) VALUES (?,?,?,?,?)",
                    (notification_id, created_at.isoformat(), kind, body, "SIMULATED/PAPER"),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("通知ID重复，拒绝重复写入") from exc
            return int(cursor.lastrowid)

    def after_seq(self, seq: int) -> tuple[dict, ...]:
        with sqlite3.connect(self.path) as con:
            rows = con.execute(
                "SELECT seq, notification_id, created_at, kind, body, label FROM notification_outbox WHERE seq>? ORDER BY seq",
                (seq,),
            ).fetchall()
        return tuple(
            {"seq": row[0], "notification_id": row[1], "created_at": row[2],
             "kind": row[3], "body": row[4], "label": row[5]}
            for row in rows
        )

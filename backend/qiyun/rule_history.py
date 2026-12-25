"""Point-in-time A-share reference-rule store.

Records are effective-dated and source-scoped. The module never infers exchange
rules from a ticker prefix or applies today's status to historical dates.
Research infrastructure only; source data must be supplied by the caller.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

RULE_TYPES = {"security_status", "suspension", "price_limit_pct", "ipo_no_limit_sessions", "industry"}
SCOPES = {"security", "board", "index"}
STATUSES = {"NORMAL", "ST", "STAR_ST", "DELISTED"}


def _validate_value(rule_type: str, value: object) -> object:
    if rule_type == "security_status":
        if value not in STATUSES:
            raise ValueError("证券状态必须是NORMAL/ST/STAR_ST/DELISTED")
        return value
    if rule_type == "suspension":
        if not isinstance(value, bool):
            raise ValueError("停牌状态必须是布尔值")
        return value
    if rule_type == "price_limit_pct":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
            raise ValueError("涨跌幅限制比例必须是(0,1]之间的数值")
        return float(value)
    if rule_type == "ipo_no_limit_sessions":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("新股无涨跌幅限制交易日数必须是非负整数")
        return value
    if rule_type == "industry":
        if not isinstance(value, str) or not value.strip():
            raise ValueError("行业分类必须是非空字符串")
        return value.strip()
    raise ValueError("不支持的历史规则类型")


@dataclass(frozen=True)
class HistoricalRule:
    rule_type: str
    scope_type: str
    scope_key: str
    effective_from: date
    effective_to: date | None
    value: object
    source: str
    batch_sha256: str

    def __post_init__(self) -> None:
        if self.rule_type not in RULE_TYPES:
            raise ValueError("不支持的历史规则类型")
        if self.scope_type not in SCOPES:
            raise ValueError("规则范围必须是security/board/index")
        if not self.scope_key.strip() or not self.source.strip():
            raise ValueError("规则范围键和来源不能为空")
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("规则结束日期不能早于生效日期")
        if len(self.batch_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.batch_sha256.lower()):
            raise ValueError("批次SHA-256必须是64位十六进制")
        _validate_value(self.rule_type, self.value)
        if self.rule_type in {"security_status", "suspension", "industry"} and self.scope_type != "security":
            raise ValueError("该规则类型必须使用security范围")
        if self.rule_type in {"price_limit_pct", "ipo_no_limit_sessions"} and self.scope_type != "board":
            raise ValueError("该规则类型必须使用board范围")

    @property
    def rule_id(self) -> str:
        payload = {
            "rule_type": self.rule_type, "scope_type": self.scope_type,
            "scope_key": self.scope_key, "effective_from": self.effective_from.isoformat(),
            "effective_to": self.effective_to.isoformat() if self.effective_to else None,
            "value": self.value, "source": self.source, "batch_sha256": self.batch_sha256,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        return hashlib.sha256(raw.encode()).hexdigest()


class HistoricalRuleStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS historical_rules (
                rule_id TEXT PRIMARY KEY, rule_type TEXT NOT NULL, scope_type TEXT NOT NULL,
                scope_key TEXT NOT NULL, effective_from TEXT NOT NULL, effective_to TEXT,
                value_json TEXT NOT NULL, source TEXT NOT NULL, batch_sha256 TEXT NOT NULL)""")
            con.execute("CREATE INDEX IF NOT EXISTS idx_rule_lookup ON historical_rules(rule_type,scope_type,scope_key,source,effective_from,effective_to)")

    @contextmanager
    def _connect(self):
        """Yield a transaction-scoped connection and always close it."""
        con = sqlite3.connect(self.path)
        try:
            con.execute("PRAGMA foreign_keys=ON")
            with con:
                yield con
        finally:
            con.close()

    @staticmethod
    def _overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
        a_end = a_to or date.max
        b_end = b_to or date.max
        return a_from <= b_end and b_from <= a_end

    def add_rules(self, rules: Iterable[HistoricalRule]) -> tuple[int, int]:
        rows = list(rules)
        if not rows:
            raise ValueError("历史规则批次不能为空")
        inserted = unchanged = 0
        # Validate conflicts in-memory before opening the transaction.
        grouped: dict[tuple[str, str, str, str], list[HistoricalRule]] = {}
        for rule in rows:
            grouped.setdefault((rule.rule_type, rule.scope_type, rule.scope_key, rule.source), []).append(rule)
        for group in grouped.values():
            ordered = sorted(group, key=lambda x: x.effective_from)
            for prev, cur in zip(ordered, ordered[1:]):
                if self._overlap(prev.effective_from, prev.effective_to, cur.effective_from, cur.effective_to):
                    if prev.rule_id != cur.rule_id:
                        raise ValueError("同批次历史规则有效期重叠")
        with self._connect() as con:
            for r in rows:
                existing = con.execute("SELECT rule_id FROM historical_rules WHERE rule_id=?", (r.rule_id,)).fetchone()
                if existing:
                    unchanged += 1
                    continue
                conflicts = con.execute("""SELECT effective_from,effective_to FROM historical_rules
                    WHERE rule_type=? AND scope_type=? AND scope_key=? AND source=?""",
                    (r.rule_type, r.scope_type, r.scope_key, r.source)).fetchall()
                for start, end in conflicts:
                    if self._overlap(r.effective_from, r.effective_to,
                                     date.fromisoformat(start), date.fromisoformat(end) if end else None):
                        raise ValueError("历史规则有效期与已有记录重叠，拒绝覆盖")
                value_json = json.dumps(r.value, ensure_ascii=False, sort_keys=True, allow_nan=False)
                con.execute("INSERT INTO historical_rules VALUES (?,?,?,?,?,?,?,?,?)",
                    (r.rule_id, r.rule_type, r.scope_type, r.scope_key, r.effective_from.isoformat(),
                     r.effective_to.isoformat() if r.effective_to else None, value_json, r.source, r.batch_sha256))
                inserted += 1
        return inserted, unchanged

    def resolve(self, rule_type: str, scope_type: str, scope_key: str,
                on_date: date, source: str) -> object | None:
        if rule_type not in RULE_TYPES or scope_type not in SCOPES or not scope_key.strip() or not source.strip():
            raise ValueError("历史规则查询参数无效")
        with self._connect() as con:
            rows = con.execute("""SELECT value_json FROM historical_rules
                WHERE rule_type=? AND scope_type=? AND scope_key=? AND source=?
                AND effective_from<=? AND (effective_to IS NULL OR effective_to>=?)
                ORDER BY effective_from""",
                (rule_type, scope_type, scope_key, source, on_date.isoformat(), on_date.isoformat())).fetchall()
        if len(rows) > 1:
            raise ValueError("历史规则存在多条同时生效记录，数据不一致")
        return None if not rows else json.loads(rows[0][0])

    def coverage(self, rule_type: str, scope_type: str, scope_key: str,
                 start: date, end: date, source: str) -> bool:
        if end < start:
            raise ValueError("覆盖检查日期范围无效")
        with self._connect() as con:
            rows = con.execute("""SELECT effective_from,effective_to FROM historical_rules
                WHERE rule_type=? AND scope_type=? AND scope_key=? AND source=?
                AND effective_from<=? AND (effective_to IS NULL OR effective_to>=?)""",
                (rule_type, scope_type, scope_key, source, end.isoformat(), start.isoformat())).fetchall()
        intervals = sorted((date.fromisoformat(a), date.fromisoformat(b) if b else date.max) for a,b in rows)
        cursor = start
        for a,b in intervals:
            if a > cursor:
                return False
            if b >= cursor:
                if b >= end:
                    return True
                cursor = date.fromordinal(b.toordinal()+1)
        return False

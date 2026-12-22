"""Transactional resource-cost budgets for research and data workloads.

This is a local SQLite governance primitive. Callers must reserve before starting
billable work and settle with provider invoices/usage receipts afterwards. It does
not observe cloud/provider spend unless those integrations submit evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
from typing import Mapping

RESOURCE_CATEGORIES = frozenset({"DATA", "COMPUTE", "STORAGE", "NETWORK", "LLM", "OTHER"})


def _money(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field}必须为非负有限金额")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field}必须为非负有限金额") from None
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -6:
        raise ValueError(f"{field}必须为非负有限金额，最多6位小数")
    return amount


def _identity(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError(f"{field}无效")
    return value.strip()


def _period(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("时间必须包含时区")
    return value.astimezone(timezone.utc).strftime("%Y-%m")


@dataclass(frozen=True)
class ResourceBudgetState:
    account_id: str
    category: str
    period: str
    limit: Decimal
    settled: Decimal
    reserved: Decimal
    available: Decimal
    over_limit: bool


@dataclass(frozen=True)
class ResourceReservation:
    reservation_id: str
    account_id: str
    category: str
    period: str
    amount: Decimal
    status: str


class ResourceCostLedger:
    """Atomic monthly cost caps, preflight reservations and immutable evidence."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        self.database = str(database)
        self.timeout = timeout
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._db()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS resource_budgets(
                    account_id TEXT NOT NULL, category TEXT NOT NULL, period TEXT NOT NULL,
                    limit_amount TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(account_id,category,period));
                CREATE TABLE IF NOT EXISTS resource_reservations(
                    reservation_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                    category TEXT NOT NULL, period TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                    amount TEXT NOT NULL, actual_amount TEXT,
                    status TEXT NOT NULL CHECK(status IN ('OPEN','SETTLED','RELEASED')),
                    evidence_ref TEXT NOT NULL, created_at TEXT NOT NULL, settled_at TEXT,
                    UNIQUE(account_id,category,period,idempotency_key));
                CREATE TABLE IF NOT EXISTS resource_cost_events(
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT, reservation_id TEXT NOT NULL,
                    event_type TEXT NOT NULL, amount TEXT NOT NULL, evidence_ref TEXT NOT NULL,
                    event_sha256 TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS resource_cost_events_no_update
                    BEFORE UPDATE ON resource_cost_events BEGIN SELECT RAISE(ABORT,'resource cost events are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS resource_cost_events_no_delete
                    BEFORE DELETE ON resource_cost_events BEGIN SELECT RAISE(ABORT,'resource cost events are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS resource_reservation_identity_immutable
                    BEFORE UPDATE ON resource_reservations
                    WHEN OLD.reservation_id != NEW.reservation_id OR OLD.account_id != NEW.account_id
                      OR OLD.category != NEW.category OR OLD.period != NEW.period
                      OR OLD.idempotency_key != NEW.idempotency_key OR OLD.amount != NEW.amount
                      OR OLD.evidence_ref != NEW.evidence_ref OR OLD.created_at != NEW.created_at
                      OR NOT ((OLD.status='OPEN' AND NEW.status IN ('SETTLED','RELEASED')))
                    BEGIN SELECT RAISE(ABORT,'resource reservation identity is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS resource_reservations_no_delete
                    BEFORE DELETE ON resource_reservations BEGIN SELECT RAISE(ABORT,'resource reservations are immutable'); END;
            """)

    def _db(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return db

    @staticmethod
    def _category(value: object) -> str:
        if not isinstance(value, str) or value not in RESOURCE_CATEGORIES:
            raise ValueError("资源类别无效")
        return value

    def set_limit(self, account_id: str, category: str, period: str, limit_amount,
                  *, changed_by: str, now: datetime) -> None:
        account = _identity(account_id, "account_id")
        category = self._category(category)
        if not isinstance(period, str) or len(period) != 7 or period[4] != "-" or not period[:4].isdigit() or not period[5:].isdigit() or not 1 <= int(period[5:]) <= 12:
            raise ValueError("预算周期必须为YYYY-MM")
        amount = _money(limit_amount, "limit_amount")
        actor = _identity(changed_by, "changed_by")
        timestamp = now.astimezone(timezone.utc).isoformat() if isinstance(now, datetime) and now.tzinfo else None
        if timestamp is None:
            raise ValueError("now必须包含时区")
        with closing(self._db()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO resource_budgets VALUES(?,?,?,?,?) ON CONFLICT(account_id,category,period) DO UPDATE SET limit_amount=excluded.limit_amount,updated_at=excluded.updated_at",
                       (account, category, period, str(amount), timestamp))
            payload = {"account": account, "category": category, "period": period,
                       "limit": str(amount), "actor": actor, "at": timestamp}
            digest = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
            db.execute("INSERT INTO resource_cost_events(reservation_id,event_type,amount,evidence_ref,event_sha256,created_at) VALUES(?,?,?,?,?,?)",
                       (f"BUDGET:{account}:{category}:{period}", "LIMIT_SET", str(amount), actor, digest, timestamp))
            db.commit()
            db.commit()

    def state(self, account_id: str, category: str, period: str) -> ResourceBudgetState:
        account = _identity(account_id, "account_id")
        category = self._category(category)
        with closing(self._db()) as db:
            budget = db.execute("SELECT limit_amount FROM resource_budgets WHERE account_id=? AND category=? AND period=?",
                                (account, category, period)).fetchone()
            if budget is None:
                raise KeyError("该账户/类别/周期未配置资源预算")
            settled = sum((Decimal(r[0]) for r in db.execute(
                "SELECT actual_amount FROM resource_reservations WHERE account_id=? AND category=? AND period=? AND status='SETTLED'",
                (account, category, period))), Decimal("0"))
            reserved = sum((Decimal(r[0]) for r in db.execute(
                "SELECT amount FROM resource_reservations WHERE account_id=? AND category=? AND period=? AND status='OPEN'",
                (account, category, period))), Decimal("0"))
        limit = Decimal(budget[0])
        available = max(Decimal("0"), limit - settled - reserved)
        return ResourceBudgetState(account, category, period, limit, settled, reserved,
                                   available, settled + reserved > limit)

    def reserve(self, *, account_id: str, category: str, period: str,
                idempotency_key: str, amount, evidence_ref: str, now: datetime) -> ResourceReservation:
        account = _identity(account_id, "account_id")
        category = self._category(category)
        key = _identity(idempotency_key, "idempotency_key")
        evidence = _identity(evidence_ref, "evidence_ref")
        cost = _money(amount, "amount")
        if cost <= 0:
            raise ValueError("预留金额必须大于0")
        timestamp = now.astimezone(timezone.utc).isoformat() if isinstance(now, datetime) and now.tzinfo else None
        if timestamp is None or _period(now) != period:
            raise ValueError("预留时间必须有时区且属于指定UTC预算月份")
        db = self._db()
        try:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM resource_reservations WHERE account_id=? AND category=? AND period=? AND idempotency_key=?",
                               (account, category, period, key)).fetchone()
            if prior:
                if prior["amount"] != str(cost) or prior["evidence_ref"] != evidence:
                    raise ValueError("资源预留幂等键冲突")
                db.commit()
                return ResourceReservation(prior["reservation_id"], account, category, period,
                                           Decimal(prior["amount"]), prior["status"])
            budget = db.execute("SELECT limit_amount FROM resource_budgets WHERE account_id=? AND category=? AND period=?",
                                (account, category, period)).fetchone()
            if budget is None:
                raise PermissionError("未配置资源预算，拒绝启动可计费任务")
            settled = sum((Decimal(r[0]) for r in db.execute(
                "SELECT actual_amount FROM resource_reservations WHERE account_id=? AND category=? AND period=? AND status='SETTLED'",
                (account, category, period))), Decimal("0"))
            reserved = sum((Decimal(r[0]) for r in db.execute(
                "SELECT amount FROM resource_reservations WHERE account_id=? AND category=? AND period=? AND status='OPEN'",
                (account, category, period))), Decimal("0"))
            if settled + reserved + cost > Decimal(budget[0]):
                raise PermissionError("资源预算不足，拒绝启动可计费任务")
            reservation_id = sha256(f"{account}|{category}|{period}|{key}".encode()).hexdigest()
            db.execute("INSERT INTO resource_reservations VALUES(?,?,?,?,?,?,NULL,'OPEN',?,?,NULL)",
                       (reservation_id, account, category, period, key, str(cost), evidence, timestamp))
            self._event(db, reservation_id, "RESERVED", cost, evidence, timestamp)
            db.commit()
            return ResourceReservation(reservation_id, account, category, period, cost, "OPEN")
        except Exception:
            if db.in_transaction: db.rollback()
            raise
        finally:
            db.close()

    def settle(self, reservation_id: str, *, actual_amount, evidence_ref: str, now: datetime) -> ResourceReservation:
        rid = _identity(reservation_id, "reservation_id")
        actual = _money(actual_amount, "actual_amount")
        evidence = _identity(evidence_ref, "evidence_ref")
        timestamp = now.astimezone(timezone.utc).isoformat() if isinstance(now, datetime) and now.tzinfo else None
        if timestamp is None:
            raise ValueError("now必须包含时区")
        db = self._db()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM resource_reservations WHERE reservation_id=?", (rid,)).fetchone()
            if row is None or row["status"] != "OPEN":
                raise PermissionError("资源预留不存在或已进入终态")
            db.execute("UPDATE resource_reservations SET status='SETTLED',actual_amount=?,settled_at=? WHERE reservation_id=? AND status='OPEN'",
                       (str(actual), timestamp, rid))
            self._event(db, rid, "SETTLED", actual, evidence, timestamp)
            db.commit()
            return ResourceReservation(rid, row["account_id"], row["category"], row["period"],
                                       Decimal(row["amount"]), "SETTLED")
        except Exception:
            if db.in_transaction: db.rollback()
            raise
        finally:
            db.close()

    def release(self, reservation_id: str, *, reason: str, now: datetime) -> None:
        rid = _identity(reservation_id, "reservation_id")
        reason = _identity(reason, "reason")
        timestamp = now.astimezone(timezone.utc).isoformat() if isinstance(now, datetime) and now.tzinfo else None
        if timestamp is None:
            raise ValueError("now必须包含时区")
        db = self._db()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM resource_reservations WHERE reservation_id=?", (rid,)).fetchone()
            if row is None or row["status"] != "OPEN":
                raise PermissionError("资源预留不存在或已进入终态")
            db.execute("UPDATE resource_reservations SET status='RELEASED',settled_at=? WHERE reservation_id=? AND status='OPEN'",
                       (timestamp, rid))
            self._event(db, rid, "RELEASED", Decimal(row["amount"]), reason, timestamp)
            db.commit()
        except Exception:
            if db.in_transaction: db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _event(db, rid: str, event_type: str, amount: Decimal, evidence: str, timestamp: str) -> None:
        payload = {"reservation_id": rid, "event_type": event_type,
                   "amount": str(amount), "evidence_ref": evidence, "created_at": timestamp}
        digest = sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        db.execute("INSERT INTO resource_cost_events(reservation_id,event_type,amount,evidence_ref,event_sha256,created_at) VALUES(?,?,?,?,?,?)",
                   (rid, event_type, str(amount), evidence, digest, timestamp))

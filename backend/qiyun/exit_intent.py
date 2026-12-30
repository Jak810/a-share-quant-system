"""Persistent A-share exit-intent ledger for research and paper simulation.

An exit intent is the durable obligation to flatten a position. Individual
order attempts may be rejected, blocked, cancelled or partially filled without
cancelling that obligation. The intent is complete only after the remaining
quantity is confirmed closed. This module never connects to a broker.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Mapping

INTENT_ACTIVE = "ACTIVE"
INTENT_COMPLETED = "COMPLETED"
INTENT_CANCELLED = "CANCELLED"
INTENT_STATUSES = {INTENT_ACTIVE, INTENT_COMPLETED, INTENT_CANCELLED}

ORDER_SUBMITTED = "SUBMITTED"
ORDER_REJECTED = "REJECTED"
ORDER_BLOCKED = "BLOCKED"
ORDER_PARTIAL = "PARTIAL"
ORDER_FILLED = "FILLED"
ORDER_CANCELLED = "CANCELLED"
ORDER_UNKNOWN = "UNKNOWN"
ORDER_STATUSES = {
    ORDER_SUBMITTED, ORDER_REJECTED, ORDER_BLOCKED, ORDER_PARTIAL,
    ORDER_FILLED, ORDER_CANCELLED, ORDER_UNKNOWN,
}
OPEN_ORDER_STATUSES = {ORDER_SUBMITTED, ORDER_UNKNOWN}

CANCEL_STRATEGY = "STRATEGY_WITHDRAWAL"
CANCEL_RISK = "RISK_CONTROL_WITHDRAWAL"
CANCEL_OPERATOR = "OPERATOR_CANCEL"
CANCEL_POSITION_CLOSED = "POSITION_FULLY_CLOSED"
CANCEL_SYSTEM_RULE = "SYSTEM_RULE_INVALID"
INTENT_CANCEL_AUTHORITIES = {
    CANCEL_STRATEGY, CANCEL_RISK, CANCEL_OPERATOR,
    CANCEL_POSITION_CLOSED, CANCEL_SYSTEM_RULE,
}

EVENT_CREATED = "INTENT_CREATED"
EVENT_ORDER_SUBMITTED = "ORDER_SUBMITTED"
EVENT_ORDER_REJECTED = "ORDER_REJECTED"
EVENT_ORDER_BLOCKED = "ORDER_BLOCKED"
EVENT_ORDER_CANCELLED = "ORDER_CANCELLED"
EVENT_PARTIAL_FILL = "PARTIAL_FILL"
EVENT_RETRY = "RETRY_SCHEDULED"
EVENT_RECOVERED = "RECOVERED"
EVENT_RECONCILED = "RECONCILED"
EVENT_INTENT_CANCELLED = "INTENT_CANCELLED"
EVENT_COMPLETED = "INTENT_COMPLETED"
EVENT_DUPLICATE_BLOCKED = "DUPLICATE_BLOCKED"


def _text(value: object, name: str, limit: int = 128) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name}必须为规范化非空字符串")
    return value


def _quantity(value: object, name: str, *, allow_zero: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name}必须为整数")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{name}必须为正整数")
    return value


def _aware(value: object, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}必须带时区")
    return value.astimezone(timezone.utc)


def _canonical_database(database: str | Path) -> str:
    if not isinstance(database, (str, Path)):
        raise TypeError("exit intent数据库路径必须为str或Path")
    raw = str(database).strip()
    if not raw or raw == ":memory:" or raw.startswith("file:"):
        raise ValueError("退出意图必须持久化到明确的SQLite文件，拒绝内存或URI别名")
    path = Path(raw).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


@dataclass(frozen=True)
class ExitIntent:
    intent_id: str
    account_id: str
    instrument: str
    strategy_id: str
    exit_reason: str
    original_quantity: int
    remaining_quantity: int
    filled_quantity: int
    status: str
    created_at: datetime
    updated_at: datetime
    source_order_id: str
    cancel_authority: str | None = None
    cancel_reason: str | None = None


@dataclass(frozen=True)
class ExitOrderAttempt:
    order_id: str
    intent_id: str
    quantity: int
    filled_quantity: int
    status: str
    session_date: date | None
    submitted_at: datetime
    reason: str


@dataclass(frozen=True)
class ExitAuditEvent:
    event_id: int
    intent_id: str
    event_type: str
    occurred_at: datetime
    reason: str
    payload: dict


class ExitIntentStore:
    """Durable intent/order store with append-only audit history."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        self.database = _canonical_database(database)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout必须为正数")
        self.timeout = float(timeout)
        with self._session() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS exit_intents (
                    intent_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    strategy_id TEXT NOT NULL,
                    exit_reason TEXT NOT NULL,
                    original_quantity INTEGER NOT NULL CHECK(original_quantity > 0),
                    remaining_quantity INTEGER NOT NULL CHECK(remaining_quantity >= 0),
                    filled_quantity INTEGER NOT NULL CHECK(filled_quantity >= 0),
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    source_order_id TEXT NOT NULL,
                    cancel_authority TEXT,
                    cancel_reason TEXT,
                    UNIQUE(account_id, source_order_id)
                );
                CREATE TABLE IF NOT EXISTS exit_order_attempts (
                    order_id TEXT PRIMARY KEY,
                    intent_id TEXT NOT NULL REFERENCES exit_intents(intent_id),
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    filled_quantity INTEGER NOT NULL CHECK(filled_quantity >= 0),
                    status TEXT NOT NULL,
                    session_date TEXT,
                    submitted_at TEXT NOT NULL,
                    reason TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS exit_intent_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    intent_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS exit_intent_events_no_update
                BEFORE UPDATE ON exit_intent_events
                BEGIN SELECT RAISE(ABORT,'exit intent events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS exit_intent_events_no_delete
                BEFORE DELETE ON exit_intent_events
                BEGIN SELECT RAISE(ABORT,'exit intent events are append-only'); END;
            """)

    @contextmanager
    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        try:
            yield db
        finally:
            db.close()

    def _event(self, db, intent_id: str, event_type: str, occurred_at: datetime,
               reason: str, payload: Mapping) -> None:
        db.execute(
            "INSERT INTO exit_intent_events(intent_id,event_type,occurred_at,reason,payload) "
            "VALUES(?,?,?,?,?)",
            (intent_id, event_type, occurred_at.isoformat(), reason,
             json.dumps(dict(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False)),
        )

    def _intent(self, row: sqlite3.Row) -> ExitIntent:
        return ExitIntent(
            intent_id=row["intent_id"], account_id=row["account_id"],
            instrument=row["instrument"], strategy_id=row["strategy_id"],
            exit_reason=row["exit_reason"], original_quantity=row["original_quantity"],
            remaining_quantity=row["remaining_quantity"], filled_quantity=row["filled_quantity"],
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            source_order_id=row["source_order_id"],
            cancel_authority=row["cancel_authority"], cancel_reason=row["cancel_reason"],
        )

    def _attempt(self, row: sqlite3.Row) -> ExitOrderAttempt:
        session = date.fromisoformat(row["session_date"]) if row["session_date"] else None
        return ExitOrderAttempt(
            order_id=row["order_id"], intent_id=row["intent_id"],
            quantity=row["quantity"], filled_quantity=row["filled_quantity"],
            status=row["status"], session_date=session,
            submitted_at=datetime.fromisoformat(row["submitted_at"]),
            reason=row["reason"],
        )

    def create_intent(
        self, *, intent_id: str, account_id: str, instrument: str, strategy_id: str,
        exit_reason: str, quantity: int, created_at: datetime, source_order_id: str,
        order_details: Mapping | None = None,
    ) -> ExitIntent:
        intent_id = _text(intent_id, "intent_id")
        account_id = _text(account_id, "account_id")
        instrument = _text(instrument, "instrument", 64)
        strategy_id = _text(strategy_id, "strategy_id")
        exit_reason = _text(exit_reason, "exit_reason", 256)
        source_order_id = _text(source_order_id, "source_order_id")
        quantity = _quantity(quantity, "quantity")
        created_at = _aware(created_at, "created_at")
        details = dict(order_details or {})
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM exit_intents WHERE intent_id=? OR (account_id=? AND source_order_id=?)",
                (intent_id, account_id, source_order_id),
            ).fetchone()
            if existing is not None:
                current = self._intent(existing)
                if (current.intent_id == intent_id and current.instrument == instrument
                        and current.original_quantity == quantity
                        and current.strategy_id == strategy_id
                        and current.source_order_id == source_order_id):
                    db.commit()
                    return current
                db.rollback()
                raise ValueError("退出意图标识或来源订单已被不同内容占用")
            db.execute(
                """INSERT INTO exit_intents(
                    intent_id,account_id,instrument,strategy_id,exit_reason,
                    original_quantity,remaining_quantity,filled_quantity,status,
                    created_at,updated_at,source_order_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (intent_id, account_id, instrument, strategy_id, exit_reason,
                 quantity, quantity, 0, INTENT_ACTIVE, created_at.isoformat(),
                 created_at.isoformat(), source_order_id),
            )
            self._event(db, intent_id, EVENT_CREATED, created_at, exit_reason, {
                "instrument": instrument, "quantity": quantity,
                "strategy_id": strategy_id, "source_order_id": source_order_id,
                "order_details": details,
            })
            db.commit()
        return self.get_intent(intent_id)

    def get_intent(self, intent_id: str) -> ExitIntent:
        intent_id = _text(intent_id, "intent_id")
        with self._session() as db:
            row = db.execute("SELECT * FROM exit_intents WHERE intent_id=?", (intent_id,)).fetchone()
        if row is None:
            raise KeyError("退出意图不存在")
        return self._intent(row)

    def list_active_intents(self, account_id: str | None = None) -> tuple[ExitIntent, ...]:
        with self._session() as db:
            if account_id is None:
                rows = db.execute(
                    "SELECT * FROM exit_intents WHERE status=? ORDER BY created_at, intent_id",
                    (INTENT_ACTIVE,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM exit_intents WHERE status=? AND account_id=? "
                    "ORDER BY created_at, intent_id",
                    (INTENT_ACTIVE, _text(account_id, "account_id")),
                ).fetchall()
        return tuple(self._intent(row) for row in rows)

    def submit_order(
        self, *, intent_id: str, order_id: str, quantity: int, submitted_at: datetime,
        session_date: date | None, reason: str = "retry_or_initial_submit",
    ) -> ExitOrderAttempt:
        intent_id = _text(intent_id, "intent_id")
        order_id = _text(order_id, "order_id")
        quantity = _quantity(quantity, "quantity")
        submitted_at = _aware(submitted_at, "submitted_at")
        reason = _text(reason, "reason", 256)
        if session_date is not None and type(session_date) is not date:
            raise ValueError("session_date必须为date")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            intent = db.execute("SELECT * FROM exit_intents WHERE intent_id=?", (intent_id,)).fetchone()
            if intent is None:
                db.rollback()
                raise KeyError("退出意图不存在")
            if intent["status"] != INTENT_ACTIVE:
                db.rollback()
                raise PermissionError("非活动退出意图不得提交新订单")
            if quantity > intent["remaining_quantity"]:
                db.rollback()
                raise ValueError("申报数量超过退出意图剩余数量，拒绝超卖")
            open_orders = db.execute(
                "SELECT order_id FROM exit_order_attempts WHERE intent_id=? AND status IN (?,?)",
                (intent_id, ORDER_SUBMITTED, ORDER_UNKNOWN),
            ).fetchall()
            if open_orders:
                self._event(db, intent_id, EVENT_DUPLICATE_BLOCKED, submitted_at,
                            "open_order_exists", {"open_order_ids": [row["order_id"] for row in open_orders]})
                db.commit()
                raise PermissionError("同一退出意图已有未终结订单，拒绝重复申报")
            existing = db.execute(
                "SELECT * FROM exit_order_attempts WHERE order_id=?", (order_id,)
            ).fetchone()
            if existing is not None:
                db.rollback()
                raise ValueError("订单标识已存在，拒绝重复订单")
            db.execute(
                """INSERT INTO exit_order_attempts(
                    order_id,intent_id,quantity,filled_quantity,status,session_date,submitted_at,reason)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (order_id, intent_id, quantity, 0, ORDER_SUBMITTED,
                 None if session_date is None else session_date.isoformat(),
                 submitted_at.isoformat(), reason),
            )
            prior_attempts = db.execute(
                "SELECT COUNT(*) FROM exit_order_attempts WHERE intent_id=?", (intent_id,)
            ).fetchone()[0]
            event_type = EVENT_ORDER_SUBMITTED if prior_attempts == 1 else EVENT_RETRY
            self._event(db, intent_id, event_type, submitted_at, reason, {
                "order_id": order_id, "quantity": quantity,
                "remaining_quantity": intent["remaining_quantity"],
            })
            db.execute(
                "UPDATE exit_intents SET updated_at=? WHERE intent_id=?",
                (submitted_at.isoformat(), intent_id),
            )
            db.commit()
        return self.get_order(order_id)

    def get_order(self, order_id: str) -> ExitOrderAttempt:
        order_id = _text(order_id, "order_id")
        with self._session() as db:
            row = db.execute(
                "SELECT * FROM exit_order_attempts WHERE order_id=?", (order_id,)
            ).fetchone()
        if row is None:
            raise KeyError("退出订单不存在")
        return self._attempt(row)

    def record_order_outcome(
        self, *, order_id: str, status: str, occurred_at: datetime, reason: str,
        filled_quantity: int = 0,
    ) -> ExitIntent:
        order_id = _text(order_id, "order_id")
        if status not in {ORDER_REJECTED, ORDER_BLOCKED, ORDER_PARTIAL, ORDER_FILLED, ORDER_UNKNOWN}:
            raise ValueError("订单结果状态无效")
        occurred_at = _aware(occurred_at, "occurred_at")
        reason = _text(reason, "reason", 256)
        filled_quantity = _quantity(filled_quantity, "filled_quantity", allow_zero=True)
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            order = db.execute(
                "SELECT * FROM exit_order_attempts WHERE order_id=?", (order_id,)
            ).fetchone()
            if order is None:
                db.rollback()
                raise KeyError("退出订单不存在")
            intent = db.execute(
                "SELECT * FROM exit_intents WHERE intent_id=?", (order["intent_id"],)
            ).fetchone()
            if intent["status"] != INTENT_ACTIVE:
                db.rollback()
                raise PermissionError("已结束的退出意图不得继续记账")
            if order["status"] not in OPEN_ORDER_STATUSES:
                db.rollback()
                raise PermissionError("已终结订单不得重复记账")
            new_filled = order["filled_quantity"] + filled_quantity
            if new_filled > order["quantity"] or filled_quantity > intent["remaining_quantity"]:
                db.rollback()
                raise ValueError("成交数量超过订单或意图剩余数量，拒绝超卖")
            if status in {ORDER_REJECTED, ORDER_BLOCKED, ORDER_UNKNOWN} and filled_quantity:
                db.rollback()
                raise ValueError("拒绝/阻断/未知状态不得同时记录新成交")
            if status == ORDER_FILLED and new_filled != order["quantity"]:
                db.rollback()
                raise ValueError("全部成交必须覆盖该订单数量")
            if status == ORDER_PARTIAL and not 0 < new_filled < order["quantity"]:
                db.rollback()
                raise ValueError("部分成交数量必须小于订单数量且大于零")
            remaining = intent["remaining_quantity"] - filled_quantity
            filled_total = intent["filled_quantity"] + filled_quantity
            db.execute(
                "UPDATE exit_order_attempts SET status=?, filled_quantity=?, reason=? WHERE order_id=?",
                (status, new_filled, reason, order_id),
            )
            db.execute(
                """UPDATE exit_intents SET remaining_quantity=?, filled_quantity=?, updated_at=?
                   WHERE intent_id=?""",
                (remaining, filled_total, occurred_at.isoformat(), intent["intent_id"]),
            )
            if filled_quantity:
                self._event(db, intent["intent_id"], EVENT_PARTIAL_FILL,
                            occurred_at, reason, {
                                "order_id": order_id, "filled_quantity": filled_quantity,
                                "remaining_quantity": remaining,
                                "awaiting_position_close_confirmation": remaining == 0,
                            })
            else:
                event = {
                    ORDER_REJECTED: EVENT_ORDER_REJECTED,
                    ORDER_BLOCKED: EVENT_ORDER_BLOCKED,
                    ORDER_UNKNOWN: EVENT_ORDER_BLOCKED,
                }[status]
                self._event(db, intent["intent_id"], event, occurred_at, reason, {
                    "order_id": order_id, "remaining_quantity": remaining,
                    "intent_still_active": True,
                })
            db.commit()
        return self.get_intent(order["intent_id"])

    def cancel_order(
        self, *, order_id: str, occurred_at: datetime, reason: str, authority: str,
    ) -> ExitIntent:
        """Cancel one order attempt. The underlying exit intent remains active."""
        order_id = _text(order_id, "order_id")
        occurred_at = _aware(occurred_at, "occurred_at")
        reason = _text(reason, "reason", 256)
        authority = _text(authority, "authority")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            order = db.execute(
                "SELECT * FROM exit_order_attempts WHERE order_id=?", (order_id,)
            ).fetchone()
            if order is None:
                db.rollback()
                raise KeyError("退出订单不存在")
            if order["status"] not in OPEN_ORDER_STATUSES:
                db.rollback()
                raise PermissionError("只有未终结订单可以撤销")
            intent = db.execute(
                "SELECT * FROM exit_intents WHERE intent_id=?", (order["intent_id"],)
            ).fetchone()
            db.execute(
                "UPDATE exit_order_attempts SET status=?, reason=? WHERE order_id=?",
                (ORDER_CANCELLED, reason, order_id),
            )
            self._event(db, intent["intent_id"], EVENT_ORDER_CANCELLED, occurred_at, reason, {
                "order_id": order_id, "authority": authority,
                "intent_status": intent["status"],
                "remaining_quantity": intent["remaining_quantity"],
                "intent_cancelled": False,
            })
            db.execute(
                "UPDATE exit_intents SET updated_at=? WHERE intent_id=?",
                (occurred_at.isoformat(), intent["intent_id"]),
            )
            db.commit()
        restored = self.get_intent(order["intent_id"])
        if restored.status != INTENT_ACTIVE or restored.remaining_quantity <= 0:
            raise RuntimeError("撤销订单后退出意图状态异常")
        return restored

    def cancel_intent(
        self, *, intent_id: str, authority: str, reason: str, occurred_at: datetime,
        actor_id: str,
    ) -> ExitIntent:
        intent_id = _text(intent_id, "intent_id")
        authority = _text(authority, "authority")
        reason = _text(reason, "reason", 256)
        actor_id = _text(actor_id, "actor_id")
        occurred_at = _aware(occurred_at, "occurred_at")
        if authority not in INTENT_CANCEL_AUTHORITIES:
            raise PermissionError("退出意图只能由授权策略、风控、操作员、平仓确认或书面系统规则取消")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            intent = db.execute("SELECT * FROM exit_intents WHERE intent_id=?", (intent_id,)).fetchone()
            if intent is None:
                db.rollback()
                raise KeyError("退出意图不存在")
            if intent["status"] != INTENT_ACTIVE:
                db.rollback()
                raise PermissionError("只有活动退出意图可以取消")
            open_orders = db.execute(
                "SELECT order_id FROM exit_order_attempts WHERE intent_id=? AND status IN (?,?,?)",
                (intent_id, ORDER_SUBMITTED, ORDER_PARTIAL, ORDER_UNKNOWN),
            ).fetchall()
            for row in open_orders:
                db.execute(
                    "UPDATE exit_order_attempts SET status=?, reason=? WHERE order_id=?",
                    (ORDER_CANCELLED, "intent_cancelled", row["order_id"]),
                )
                self._event(db, intent_id, EVENT_ORDER_CANCELLED, occurred_at,
                            "intent_cancelled", {"order_id": row["order_id"], "authority": authority})
            db.execute(
                """UPDATE exit_intents SET status=?, cancel_authority=?, cancel_reason=?, updated_at=?
                   WHERE intent_id=?""",
                (INTENT_CANCELLED, authority, reason, occurred_at.isoformat(), intent_id),
            )
            self._event(db, intent_id, EVENT_INTENT_CANCELLED, occurred_at, reason, {
                "authority": authority, "actor_id": actor_id,
                "remaining_quantity": intent["remaining_quantity"],
            })
            db.commit()
        return self.get_intent(intent_id)

    def confirm_position_closed(
        self, *, intent_id: str, position_quantity: int, occurred_at: datetime,
        require_flat: bool = False,
    ) -> ExitIntent:
        intent = self.get_intent(intent_id)
        occurred_at = _aware(occurred_at, "occurred_at")
        position_quantity = _quantity(position_quantity, "position_quantity", allow_zero=True)
        if type(require_flat) is not bool:
            raise ValueError("require_flat必须为bool")
        if intent.status != INTENT_ACTIVE:
            return intent
        if intent.remaining_quantity != 0:
            raise PermissionError("持仓或退出意图剩余数量未确认归零，不得宣告退出完成")
        if require_flat and position_quantity != 0:
            raise PermissionError("持仓或退出意图剩余数量未确认归零，不得宣告退出完成")
        if intent.filled_quantity < intent.original_quantity:
            raise PermissionError("退出意图尚未完成全部目标数量，不得宣告退出完成")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE exit_intents SET status=?, updated_at=? WHERE intent_id=?",
                (INTENT_COMPLETED, occurred_at.isoformat(), intent_id),
            )
            self._event(db, intent_id, EVENT_COMPLETED, occurred_at, "position_confirmed_closed", {
                "position_quantity": position_quantity,
            })
            db.commit()
        return self.get_intent(intent_id)

    def recover_active_intents(self, *, recovered_at: datetime) -> tuple[ExitIntent, ...]:
        recovered_at = _aware(recovered_at, "recovered_at")
        active = self.list_active_intents()
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            for intent in active:
                self._event(db, intent.intent_id, EVENT_RECOVERED, recovered_at,
                            "restart_or_reconnect", {
                                "remaining_quantity": intent.remaining_quantity,
                                "filled_quantity": intent.filled_quantity,
                            })
            db.commit()
        return active

    def reconcile(
        self, *, account_id: str, positions: Mapping[str, int],
        open_order_ids: set[str] | None = None, occurred_at: datetime,
    ) -> dict:
        """Reconcile persisted intents against actual positions and open orders."""
        account_id = _text(account_id, "account_id")
        occurred_at = _aware(occurred_at, "occurred_at")
        if not isinstance(positions, Mapping):
            raise TypeError("positions必须为映射")
        open_order_ids = set(open_order_ids or ())
        findings: list[str] = []
        active = self.list_active_intents(account_id)
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            for intent in active:
                held = positions.get(intent.instrument, 0)
                if isinstance(held, bool) or not isinstance(held, int) or held < 0:
                    db.rollback()
                    raise ValueError("持仓数量无效")
                if intent.remaining_quantity > held:
                    findings.append(
                        f"{intent.intent_id}:remaining_exceeds_position"
                    )
                attempts = db.execute(
                    "SELECT * FROM exit_order_attempts WHERE intent_id=?",
                    (intent.intent_id,),
                ).fetchall()
                for attempt in attempts:
                    if attempt["status"] in OPEN_ORDER_STATUSES and attempt["order_id"] not in open_order_ids:
                        db.execute(
                            "UPDATE exit_order_attempts SET status=?, reason=? WHERE order_id=?",
                            (ORDER_UNKNOWN, "missing_after_recovery", attempt["order_id"]),
                        )
                        findings.append(f"{attempt['order_id']}:marked_unknown")
                self._event(db, intent.intent_id, EVENT_RECONCILED, occurred_at,
                            "position_and_order_reconciliation", {
                                "held": held, "remaining_quantity": intent.remaining_quantity,
                                "findings": findings,
                            })
            db.commit()
        return {
            "account_id": account_id,
            "active_intent_count": len(active),
            "findings": tuple(findings),
            "safe_to_retry": not any(item.endswith("remaining_exceeds_position") for item in findings),
        }

    def list_audit(self, intent_id: str) -> tuple[ExitAuditEvent, ...]:
        intent_id = _text(intent_id, "intent_id")
        with self._session() as db:
            rows = db.execute(
                "SELECT * FROM exit_intent_events WHERE intent_id=? ORDER BY event_id",
                (intent_id,),
            ).fetchall()
        return tuple(
            ExitAuditEvent(
                event_id=row["event_id"], intent_id=row["intent_id"],
                event_type=row["event_type"],
                occurred_at=datetime.fromisoformat(row["occurred_at"]),
                reason=row["reason"], payload=json.loads(row["payload"]),
            )
            for row in rows
        )

    def rescale_active_intent(
        self, *, intent_id: str, numerator: int, denominator: int, occurred_at: datetime,
        reason: str = "corporate_action_quantity_rescale",
    ) -> ExitIntent:
        intent_id = _text(intent_id, "intent_id")
        occurred_at = _aware(occurred_at, "occurred_at")
        reason = _text(reason, "reason", 256)
        if (isinstance(numerator, bool) or not isinstance(numerator, int) or numerator <= 0
                or isinstance(denominator, bool) or not isinstance(denominator, int) or denominator <= 0):
            raise ValueError("送转比例必须为正整数")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM exit_intents WHERE intent_id=?", (intent_id,)).fetchone()
            if row is None:
                db.rollback()
                raise KeyError("退出意图不存在")
            if row["status"] != INTENT_ACTIVE:
                db.commit()
                return self._intent(row)
            for field in ("original_quantity", "remaining_quantity", "filled_quantity"):
                scaled = row[field] * numerator
                if scaled % denominator:
                    db.rollback()
                    raise ValueError("公司行为导致退出意图产生碎股，拒绝猜测取整规则")
            original = row["original_quantity"] * numerator // denominator
            remaining = row["remaining_quantity"] * numerator // denominator
            filled = row["filled_quantity"] * numerator // denominator
            db.execute(
                """UPDATE exit_intents SET original_quantity=?, remaining_quantity=?,
                   filled_quantity=?, updated_at=? WHERE intent_id=?""",
                (original, remaining, filled, occurred_at.isoformat(), intent_id),
            )
            self._event(db, intent_id, EVENT_RECONCILED, occurred_at, reason, {
                "numerator": numerator, "denominator": denominator,
                "remaining_quantity": remaining,
            })
            db.commit()
        return self.get_intent(intent_id)

    def eligible_retry_quantity(
        self, *, intent_id: str, sellable_quantity: int, suspended: bool,
        limit_down: bool, session_open: bool,
    ) -> int:
        intent = self.get_intent(intent_id)
        if intent.status != INTENT_ACTIVE:
            return 0
        if not session_open or suspended or limit_down:
            return 0
        if isinstance(sellable_quantity, bool) or not isinstance(sellable_quantity, int) or sellable_quantity < 0:
            raise ValueError("可卖数量无效")
        return min(intent.remaining_quantity, sellable_quantity)

    def content_digest(self) -> str:
        with self._session() as db:
            intents = [dict(row) for row in db.execute("SELECT * FROM exit_intents ORDER BY intent_id")]
            orders = [dict(row) for row in db.execute("SELECT * FROM exit_order_attempts ORDER BY order_id")]
            events = [dict(row) for row in db.execute("SELECT * FROM exit_intent_events ORDER BY event_id")]
        payload = json.dumps({"intents": intents, "orders": orders, "events": events},
                             sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return sha256(payload.encode("utf-8")).hexdigest()

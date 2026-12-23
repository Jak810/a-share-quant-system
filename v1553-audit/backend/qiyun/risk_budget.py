"""Persistent, fail-closed central loss-risk budget ledger.

This SQLite implementation is a single-host transactional reference adapter,
not a claim of production-grade distributed database/high-availability support.
It accounts for loss-risk budget only; market-value exposure and concentration
are separate ledgers and must never be converted into this unit implicitly.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import uuid

_SCOPES = ("ACCOUNT", "ASSET", "STRATEGY")
_ASSETS = {"STOCK", "ETF"}
_TERMINAL = {"CANCELLED", "REJECTED"}


def _amount(value: object, field: str, *, allow_zero: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field}必须是有限数值")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field}必须是有限数值") from None
    if not result.is_finite() or result < 0 or (not allow_zero and result == 0):
        raise ValueError(f"{field}必须是有限{'非负' if allow_zero else '正'}数")
    return result.normalize()


def _identity(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError(f"{field}不能为空且长度不得超过128")
    return value.strip()


@dataclass(frozen=True)
class BudgetState:
    account_id: str
    scope: str
    scope_key: str
    limit: Decimal
    reserved: Decimal
    committed: Decimal
    available: Decimal


@dataclass(frozen=True)
class Reservation:
    reservation_id: str
    account_id: str
    asset_type: str
    strategy_id: str
    policy_id: str
    policy_version: str
    policy_sha256: str
    amount: Decimal
    remaining: Decimal
    committed: Decimal
    status: str


class RiskBudgetLedger:
    """Atomic hierarchical budget reservations backed by SQLite transactions."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        self.database = str(database)
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError("timeout必须为正数")
        self.timeout = float(timeout)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._session() as conn:
            conn.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS budget_limits (
                    account_id TEXT NOT NULL,
                    scope TEXT NOT NULL CHECK(scope IN ('ACCOUNT','ASSET','STRATEGY')),
                    scope_key TEXT NOT NULL,
                    limit_amount TEXT NOT NULL,
                    reserved_amount TEXT NOT NULL DEFAULT '0',
                    committed_amount TEXT NOT NULL DEFAULT '0',
                    PRIMARY KEY(account_id, scope, scope_key)
                );
                CREATE TABLE IF NOT EXISTS reservations (
                    reservation_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    asset_type TEXT NOT NULL CHECK(asset_type IN ('STOCK','ETF')),
                    strategy_id TEXT NOT NULL,
                    policy_id TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    policy_sha256 TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    remaining TEXT NOT NULL,
                    committed TEXT NOT NULL DEFAULT '0',
                    status TEXT NOT NULL CHECK(status IN ('OPEN','PARTIALLY_FILLED','UNKNOWN','CANCELLED','REJECTED','COMPLETED')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(account_id, idempotency_key)
                );
                CREATE TABLE IF NOT EXISTS fills (
                    fill_id TEXT PRIMARY KEY,
                    reservation_id TEXT NOT NULL REFERENCES reservations(reservation_id),
                    risk_amount TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS budget_releases (
                    release_id TEXT PRIMARY KEY,
                    reservation_id TEXT NOT NULL REFERENCES reservations(reservation_id),
                    risk_amount TEXT NOT NULL,
                    evidence_id TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS budget_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    reservation_id TEXT,
                    idempotency_key TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS budget_events_no_update
                BEFORE UPDATE ON budget_events BEGIN SELECT RAISE(ABORT, 'budget events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS budget_events_no_delete
                BEFORE DELETE ON budget_events BEGIN SELECT RAISE(ABORT, 'budget events are append-only'); END;
                COMMIT;
            """)

    def _connect(self, timeout: float | None = None) -> sqlite3.Connection:
        timeout = self.timeout if timeout is None else timeout
        conn = sqlite3.connect(self.database, timeout=timeout, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
        return conn

    @contextmanager
    def _session(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _keys(asset_type: str, strategy_id: str) -> tuple[tuple[str, str], ...]:
        return (("ACCOUNT", "*"), ("ASSET", asset_type), ("STRATEGY", strategy_id))

    @staticmethod
    def _event(conn: sqlite3.Connection, event_type: str, account_id: str,
               reservation_id: str | None, idem: str | None, payload: dict) -> None:
        conn.execute("INSERT INTO budget_events(event_type,account_id,reservation_id,idempotency_key,payload) VALUES(?,?,?,?,?)",
                     (event_type, account_id, reservation_id, idem,
                      json.dumps(payload, sort_keys=True, separators=(",", ":"))))

    def configure_limit(self, account_id: str, scope: str, scope_key: str, limit: object) -> BudgetState:
        account_id = _identity(account_id, "account_id")
        if scope not in _SCOPES:
            raise ValueError("预算scope无效")
        expected = {"ACCOUNT": "*", "ASSET": None, "STRATEGY": None}[scope]
        scope_key = _identity(scope_key, "scope_key")
        if expected is not None and scope_key != expected:
            raise ValueError("账户总预算scope_key必须为*")
        if scope == "ASSET" and scope_key not in _ASSETS:
            raise ValueError("资产预算仅支持STOCK/ETF")
        amount = _amount(limit, "limit")
        with self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?",
                               (account_id, scope, scope_key)).fetchone()
            if row and amount < Decimal(row["reserved_amount"]) + Decimal(row["committed_amount"]):
                conn.rollback()
                raise ValueError("新预算上限低于已预留与已占用风险，不允许下调")
            conn.execute("""INSERT INTO budget_limits(account_id,scope,scope_key,limit_amount)
                            VALUES(?,?,?,?) ON CONFLICT(account_id,scope,scope_key)
                            DO UPDATE SET limit_amount=excluded.limit_amount""",
                         (account_id, scope, scope_key, str(amount)))
            self._event(conn, "LIMIT_CONFIGURED", account_id, None, None,
                        {"scope": scope, "scope_key": scope_key, "limit": str(amount)})
            conn.commit()
        return self.get_state(account_id, scope, scope_key)

    def get_state(self, account_id: str, scope: str, scope_key: str) -> BudgetState:
        account_id = _identity(account_id, "account_id")
        with self._session() as conn:
            row = conn.execute("SELECT * FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?",
                               (account_id, scope, scope_key)).fetchone()
        if row is None:
            raise KeyError(f"未配置预算：{account_id}/{scope}/{scope_key}")
        limit, reserved, committed = map(Decimal, (row["limit_amount"], row["reserved_amount"], row["committed_amount"]))
        return BudgetState(account_id, scope, scope_key, limit, reserved, committed,
                           limit - reserved - committed)


    def reserve(self, *, account_id: str, asset_type: str, strategy_id: str,
                amount: object, idempotency_key: str, policy_id: str,
                policy_version: str, policy_sha256: str) -> Reservation:
        """Closed legacy entry: production reservations require RiskControlledOrderCoordinator."""
        raise PermissionError(
            "独立预算预留入口已封闭；必须通过RiskControlledOrderCoordinator.create_order"
        )

    @staticmethod
    def _reservation(row: sqlite3.Row) -> Reservation:
        return Reservation(row["reservation_id"], row["account_id"], row["asset_type"],
                           row["strategy_id"], row["policy_id"], row["policy_version"],
                           row["policy_sha256"], Decimal(row["amount"]), Decimal(row["remaining"]),
                           Decimal(row["committed"]), row["status"])

    def get_reservation(self, reservation_id: str) -> Reservation:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM reservations WHERE reservation_id=?",
                               (_identity(reservation_id, "reservation_id"),)).fetchone()
        if row is None:
            raise KeyError("预算预留不存在")
        return self._reservation(row)

    def commit_fill(self, *, reservation_id: str, fill_id: str, risk_amount: object) -> Reservation:
        """Blocked legacy write API;成交预算只能由统一事务协调器提交。"""
        raise PermissionError("独立预算成交写入已封闭；必须通过UnifiedFillCoordinator.post_fill")
    def mark_unknown(self, reservation_id: str, *, reason: str) -> Reservation:
        rid = _identity(reservation_id, "reservation_id")
        reason = _identity(reason, "reason")
        with self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM reservations WHERE reservation_id=?", (rid,)).fetchone()
            if row is None:
                conn.rollback(); raise KeyError("预算预留不存在")
            if row["status"] in _TERMINAL | {"COMPLETED"}:
                conn.rollback(); raise ValueError("终态预留不能标记为UNKNOWN")
            if row["status"] != "UNKNOWN":
                conn.execute("UPDATE reservations SET status='UNKNOWN' WHERE reservation_id=?", (rid,))
                self._event(conn, "ORDER_UNKNOWN_BUDGET_FROZEN", row["account_id"], rid, None, {"reason": reason})
            conn.commit()
        return self.get_reservation(rid)

    def release_terminal(self, reservation_id: str, *, terminal_status: str,
                         confirmation_id: str) -> Reservation:
        """Blocked: terminal release must update order and budget in one lifecycle transaction."""
        _identity(reservation_id, "reservation_id")
        _identity(confirmation_id, "confirmation_id")
        if terminal_status not in _TERMINAL:
            raise ValueError("仅明确确认的CANCELLED/REJECTED可释放预算")
        reservation = self.get_reservation(reservation_id)
        if reservation.status == "UNKNOWN":
            raise ValueError("UNKNOWN预算保持冻结；必须先完成独立对账恢复流程")
        raise PermissionError("独立终态预算释放已封闭；必须通过OrderLifecycleLedger统一事务")

    def release_committed(self, *, reservation_id: str, release_id: str,
                          risk_amount: object, evidence_id: str) -> Reservation:
        """Disabled legacy release API: a caller-supplied evidence ID is not proof.

        Committed risk can only be reduced by a future coordinator that verifies
        independently authenticated position/close-out evidence and atomically
        binds it to accounting, holdings, exposure ledgers and budget state.
        """
        _identity(reservation_id, "reservation_id")
        _identity(release_id, "release_id")
        _identity(evidence_id, "evidence_id")
        _amount(risk_amount, "risk_amount")
        raise PermissionError(
            "已占用风险释放入口已封闭：调用方自报evidence_id不是独立持仓减仓证据；"
            "必须通过经认证的仓位/成交对账协调器统一事务处理"
        )

    def list_events(self, account_id: str) -> tuple[dict, ...]:
        account_id = _identity(account_id, "account_id")
        with self._session() as conn:
            rows = conn.execute("SELECT * FROM budget_events WHERE account_id=? ORDER BY event_id", (account_id,)).fetchall()
        return tuple({**dict(row), "payload": json.loads(row["payload"])} for row in rows)

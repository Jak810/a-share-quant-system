"""Paper-only order lifecycle atomically bound to the central risk budget ledger.

No broker connectivity or order submission is implemented here.  The order,
fill, reservation and hierarchical budget mutations share one SQLite database
and one IMMEDIATE transaction.  This is a single-host reference adapter.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from time import time
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

_TERMINAL = {"CANCELLED", "REJECTED", "FILLED"}
_ALLOWED = {"CREATED", "ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING", "CANCELLED", "REJECTED", "FILLED", "UNKNOWN", "RECONCILED"}


def _id(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128:
        raise ValueError(f"{name}不能为空且长度不得超过128")
    return value.strip()


def _positive(value: object, name: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name}必须为有限正数")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{name}必须为有限正数") from None
    if not result.is_finite() or result <= 0:
        raise ValueError(f"{name}必须为有限正数")
    return result.normalize()


@dataclass(frozen=True)
class OrderRecord:
    order_id: str
    account_id: str
    reservation_id: str
    client_order_id: str
    instrument: str
    side: str
    quantity: int
    filled_quantity: int
    status: str
    policy_id: str
    policy_version: str
    policy_sha256: str


class OrderLifecycleLedger:
    """Atomic paper order/fill state machine sharing RiskBudgetLedger's DB."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0,
                 authoritative_report_verifier=None, max_report_age_seconds: int = 30,
                 clock=time):
        self.database = str(database)
        self.authoritative_report_verifier = authoritative_report_verifier
        if isinstance(max_report_age_seconds, bool) or not isinstance(max_report_age_seconds, int) or max_report_age_seconds <= 0:
            raise ValueError("max_report_age_seconds必须为正整数")
        if not callable(clock):
            raise ValueError("clock必须可调用")
        self.max_report_age_seconds = max_report_age_seconds
        self.clock = clock
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout必须为正数")
        self.timeout = float(timeout)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._session() as conn:
            conn.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS lifecycle_orders (
                    order_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    reservation_id TEXT NOT NULL UNIQUE REFERENCES reservations(reservation_id),
                    client_order_id TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    filled_quantity INTEGER NOT NULL DEFAULT 0 CHECK(filled_quantity >= 0),
                    status TEXT NOT NULL CHECK(status IN ('CREATED','ACKNOWLEDGED','PARTIALLY_FILLED','CANCEL_PENDING','CANCELLED','REJECTED','FILLED','UNKNOWN','RECONCILED')),
                    policy_id TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    policy_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(account_id, client_order_id)
                );
                CREATE TABLE IF NOT EXISTS lifecycle_fills (
                    fill_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL REFERENCES lifecycle_orders(order_id),
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    risk_amount TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS lifecycle_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    event_key TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS lifecycle_events_no_update BEFORE UPDATE ON lifecycle_events
                BEGIN SELECT RAISE(ABORT, 'lifecycle events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS lifecycle_events_no_delete BEFORE DELETE ON lifecycle_events
                BEGIN SELECT RAISE(ABORT, 'lifecycle events are append-only'); END;
                CREATE TABLE IF NOT EXISTS lifecycle_authoritative_reports (
                    report_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES lifecycle_orders(order_id),
                    account_id TEXT NOT NULL, source_id TEXT NOT NULL, source_sequence INTEGER NOT NULL CHECK(source_sequence >= 1),
                    status TEXT NOT NULL CHECK(status IN ('CANCELLED','REJECTED')),
                    cumulative_filled_quantity INTEGER NOT NULL CHECK(cumulative_filled_quantity >= 0),
                    as_of TEXT NOT NULL, nonce TEXT NOT NULL, payload_sha256 TEXT NOT NULL, signature TEXT NOT NULL,
                    signed_envelope BLOB, envelope_sha256 TEXT, broker_key_id TEXT,
                    trust_registry_version INTEGER, broker_verified_at TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(source_id, account_id, source_sequence), UNIQUE(source_id, account_id, nonce)
                );
                CREATE TRIGGER IF NOT EXISTS lifecycle_authoritative_reports_no_update BEFORE UPDATE ON lifecycle_authoritative_reports
                BEGIN SELECT RAISE(ABORT, 'authoritative reports are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS lifecycle_authoritative_reports_no_delete BEFORE DELETE ON lifecycle_authoritative_reports
                BEGIN SELECT RAISE(ABORT, 'authoritative reports are immutable'); END;
                CREATE TABLE IF NOT EXISTS reconciliation_locks (
                    account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                    reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                COMMIT;
            """)
        # Additive migration for existing PAPER databases. Historical rows remain
        # NULL and are not reclassified as broker-authenticated evidence.
        with self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            report_columns = {row[1] for row in conn.execute(
                "PRAGMA table_info(lifecycle_authoritative_reports)"
            )}
            for column, declaration in (
                ("signed_envelope", "BLOB"),
                ("envelope_sha256", "TEXT"),
                ("broker_key_id", "TEXT"),
                ("trust_registry_version", "INTEGER"),
                ("broker_verified_at", "TEXT"),
            ):
                if column not in report_columns:
                    conn.execute(
                        f"ALTER TABLE lifecycle_authoritative_reports ADD COLUMN {column} {declaration}"
                    )
            conn.commit()

    @contextmanager
    def _session(self):
        conn = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _event(conn, order_id, account_id, event_type, event_key, payload):
        conn.execute("INSERT INTO lifecycle_events(order_id,account_id,event_type,event_key,payload) VALUES(?,?,?,?,?)",
                     (order_id, account_id, event_type, event_key,
                      json.dumps(payload, sort_keys=True, separators=(",", ":"))))

    @staticmethod
    def _record(row):
        return OrderRecord(row["order_id"], row["account_id"], row["reservation_id"],
                           row["client_order_id"], row["instrument"], row["side"],
                           row["quantity"], row["filled_quantity"], row["status"],
                           row["policy_id"], row["policy_version"], row["policy_sha256"])

    def get_order(self, order_id: str) -> OrderRecord:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (_id(order_id, "order_id"),)).fetchone()
        if row is None:
            raise KeyError("订单不存在")
        return self._record(row)


    def create_paper_order(self, *, reservation_id: str, client_order_id: str,
                           instrument: str, side: str, quantity: int) -> OrderRecord:
        """Closed legacy entry: orders must be created by the risk-controlled coordinator."""
        raise PermissionError(
            "独立订单创建入口已封闭；必须通过RiskControlledOrderCoordinator.create_order"
        )

    def acknowledge(self, order_id: str, *, acknowledgement_id: str) -> OrderRecord:
        return self._transition(order_id, {"CREATED"}, "ACKNOWLEDGED", "ACKNOWLEDGED", _id(acknowledgement_id, "acknowledgement_id"))

    def request_cancel(self, order_id: str, *, request_id: str) -> OrderRecord:
        return self._transition(order_id, {"ACKNOWLEDGED", "PARTIALLY_FILLED"}, "CANCEL_PENDING", "CANCEL_REQUESTED", _id(request_id, "request_id"))

    def mark_unknown(self, order_id: str, *, reason: str) -> OrderRecord:
        return self._transition(order_id, {"CREATED", "ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING"}, "UNKNOWN", "ORDER_UNKNOWN_BUDGET_FROZEN", _id(reason, "reason"))

    def _transition(self, order_id, allowed, new_status, event_type, event_key):
        oid = _id(order_id, "order_id")
        with self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (oid,)).fetchone()
            if row is None:
                conn.rollback(); raise KeyError("订单不存在")
            if row["status"] == new_status:
                conn.commit(); return self.get_order(oid)
            if row["status"] not in allowed:
                conn.rollback(); raise ValueError(f"订单状态{row['status']}不允许该操作")
            conn.execute("UPDATE lifecycle_orders SET status=?,updated_at=CURRENT_TIMESTAMP WHERE order_id=?", (new_status, oid))
            if new_status == "UNKNOWN":
                conn.execute("UPDATE reservations SET status='UNKNOWN' WHERE reservation_id=?", (row["reservation_id"],))
                payload = {"from": row["status"], "to": new_status, "reason": event_key,
                           "budget_action": "FREEZE_REMAINING_RESERVATION"}
                conn.execute("INSERT INTO budget_events(event_type,account_id,reservation_id,idempotency_key,payload) VALUES(?,?,?,?,?)",
                             ("ORDER_UNKNOWN_BUDGET_FROZEN", row["account_id"], row["reservation_id"], event_key,
                              json.dumps(payload, sort_keys=True, separators=(",", ":"))))
            else:
                payload = {"from": row["status"], "to": new_status}
            self._event(conn, oid, row["account_id"], event_type, event_key, payload)
            conn.commit()
        return self.get_order(oid)

    def record_fill(self, *, order_id: str, fill_id: str, quantity: int, risk_amount: object) -> OrderRecord:
        """Blocked legacy write API;订单成交只能由统一事务协调器登记。"""
        raise PermissionError("独立订单成交写入已封闭；必须通过UnifiedFillCoordinator.post_fill")

    def reject_order(self, order_id: str, *, rejection_id: str, reason: str) -> OrderRecord:
        """Disabled legacy API: caller-asserted rejection is not authoritative evidence."""
        _id(order_id, "order_id")
        _id(rejection_id, "rejection_id")
        _id(reason, "reason")
        raise PermissionError(
            "拒单确认入口已封闭：调用方自报rejection_id不能释放预算；"
            "必须由独立来源认证的拒单报告在统一对账事务中确认"
        )

    def confirm_cancel(self, order_id: str, *, confirmation_id: str) -> OrderRecord:
        """Disabled legacy API: an identifier supplied by the caller is not cancel evidence.

        Releasing a live reservation requires a future reconciliation coordinator
        to verify an authenticated broker/exchange report and atomically bind its
        source sequence, cumulative executed quantity, order state and budget
        release. This paper-only ledger has no production trust root, so it fails
        closed instead of treating an arbitrary string as proof.
        """
        _id(order_id, "order_id")
        _id(confirmation_id, "confirmation_id")
        raise PermissionError(
            "撤单确认入口已封闭：调用方提供的confirmation_id不是权威撤单证据；"
            "必须由独立来源认证的订单/成交报告在统一对账事务中确认并释放剩余预算"
        )

    def reconcile_unknown_cancel(self, order_id: str, *, authoritative_confirmation_id: str) -> OrderRecord:
        """Disabled: a caller-supplied identifier is not proof of an authoritative terminal state.

        UNKNOWN can only be resolved by a future reconciliation coordinator that
        verifies signed source evidence and commits report, order, reservation,
        hierarchical budgets, and audit events in one transaction.
        """
        _id(order_id, "order_id")
        _id(authoritative_confirmation_id, "authoritative_confirmation_id")
        raise PermissionError("UNKNOWN恢复已封闭：必须经独立来源认证、报告校验及统一对账事务，不接受调用方自报确认编号")


    @staticmethod
    def _canonical_report(payload: dict) -> bytes:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")

    def apply_authoritative_terminal_report(self, order_id: str, *, source_id: str,
                                            source_sequence: int, status: str,
                                            cumulative_filled_quantity: int, as_of: str,
                                            nonce: str, signature: str,
                                            signed_envelope: bytes | None = None) -> OrderRecord:
        """Apply a signed broker terminal report and release only its unfilled reserve.

        The injected verifier is the trust root. This adapter never supplies one;
        absent a production verifier the operation remains fail-closed. Reports are
        persisted with the order and hierarchical budget release in one SQLite
        IMMEDIATE transaction. This is a single-host reference implementation.
        """
        oid = _id(order_id, "order_id")
        source_id = _id(source_id, "source_id")
        nonce = _id(nonce, "nonce")
        signature = _id(signature, "signature")
        if status not in {"CANCELLED", "REJECTED"}:
            raise ValueError("仅支持权威CANCELLED/REJECTED终态报告")
        if isinstance(source_sequence, bool) or not isinstance(source_sequence, int) or source_sequence < 1:
            raise ValueError("source_sequence必须为正整数")
        if isinstance(cumulative_filled_quantity, bool) or not isinstance(cumulative_filled_quantity, int) or cumulative_filled_quantity < 0:
            raise ValueError("cumulative_filled_quantity必须为非负整数")
        try:
            parsed = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            raise ValueError("as_of必须为ISO-8601时间") from None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("as_of必须包含时区")
        age = self.clock() - parsed.astimezone(timezone.utc).timestamp()
        if age < -1 or age > self.max_report_age_seconds:
            raise ValueError("权威订单报告超出有效时间窗口")
        if self.authoritative_report_verifier is None:
            raise PermissionError("未配置独立权威来源验证器，拒绝订单终态确认")
        with self._session() as conn:
            order = conn.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (oid,)).fetchone()
            if order is None:
                raise KeyError("订单不存在")
            payload = {"order_id": oid, "account_id": order["account_id"],
                       "source_id": source_id, "source_sequence": source_sequence,
                       "status": status, "cumulative_filled_quantity": cumulative_filled_quantity,
                       "order_quantity": order["quantity"], "instrument": order["instrument"],
                       "side": order["side"], "as_of": parsed.astimezone(timezone.utc).isoformat(),
                       "nonce": nonce}
            message = self._canonical_report(payload)
            verifier = self.authoritative_report_verifier
            digest = sha256(message).hexdigest()
            report_id = sha256((source_id + "|" + order["account_id"] + "|" + oid + "|" + str(source_sequence) + "|" + digest).encode()).hexdigest()

            def verify_current_report():
                scope_lookup = getattr(verifier, "is_source_authorized", None)
                if callable(scope_lookup):
                    try:
                        scoped = scope_lookup(order["account_id"], source_id)
                    except Exception as exc:
                        raise PermissionError("权威来源账户/报告类型授权查询异常") from exc
                    if scoped is not True:
                        raise PermissionError("权威ORDERS来源未获该账户授权")
                receipt_verifier = getattr(verifier, "verify_with_receipt", None)
                try:
                    if callable(receipt_verifier):
                        receipt = receipt_verifier(
                            source_id=source_id, account_id=order["account_id"],
                            message=message, signature=signature,
                            signed_envelope=signed_envelope, order_id=oid,
                            source_sequence=source_sequence, status=status,
                            cumulative_filled_quantity=cumulative_filled_quantity,
                            report_id=report_id, nonce=nonce)
                        if receipt is None:
                            raise PermissionError("权威ORDERS验签未返回可信收据")
                        return receipt
                    accepted = verifier.verify(
                        source_id=source_id, account_id=order["account_id"],
                        message=message, signature=signature)
                except Exception as exc:
                    if isinstance(exc, PermissionError):
                        raise
                    raise PermissionError("权威来源验证器异常，拒绝订单终态确认") from exc
                if accepted is not True:
                    raise PermissionError("权威来源签名验证失败，拒绝订单终态确认")
                return None

            receipt = verify_current_report()
            conn.execute("BEGIN IMMEDIATE")
            # Signature verification may be slow and BEGIN IMMEDIATE may wait
            # behind another writer. Re-check freshness only after acquiring
            # the write lock so an evidence report cannot expire while queued
            # and still release reserved risk.
            locked_age = self.clock() - parsed.astimezone(timezone.utc).timestamp()
            if locked_age < -1 or locked_age > self.max_report_age_seconds:
                conn.rollback()
                raise ValueError("权威订单报告在等待事务锁期间已超出有效时间窗口")
            # An account-level reconciliation lock is a hard write barrier.
            # Even a cryptographically valid terminal report must not release
            # reservations while another discrepancy (e.g. fill mismatch,
            # replay conflict, or sequence rollback) remains unresolved.
            account_lock = conn.execute(
                "SELECT locked,reason FROM reconciliation_locks WHERE account_id=?",
                (order["account_id"],)).fetchone()
            if account_lock is not None and account_lock["locked"]:
                conn.rollback()
                raise PermissionError(
                    "账户处于对账锁定状态，禁止订单终态报告修改预算；"
                    "必须先完成独立对账及双人解锁"
                )
            # Re-read current broker trust after acquiring the write lock. A key
            # revoked while waiting for SQLite must not authorize budget release.
            try:
                receipt = verify_current_report()
            except Exception:
                conn.rollback()
                raise
            broker_key_id = trust_registry_version = broker_verified_at = envelope_digest = None
            if signed_envelope is not None:
                verified_at = getattr(receipt, "verified_at", None)
                key_id = getattr(receipt, "key_id", None)
                registry_version = getattr(receipt, "registry_version", None)
                envelope_digest = getattr(receipt, "envelope_sha256", None)
                if (not isinstance(signed_envelope, bytes) or not signed_envelope
                        or not isinstance(key_id, str) or not key_id.strip()
                        or isinstance(registry_version, bool) or not isinstance(registry_version, int)
                        or registry_version < 1
                        or not isinstance(verified_at, datetime) or verified_at.tzinfo is None
                        or verified_at.utcoffset() is None
                        or not isinstance(envelope_digest, str) or len(envelope_digest) != 64
                        or envelope_digest != sha256(signed_envelope).hexdigest()):
                    conn.rollback()
                    raise PermissionError("权威ORDERS验签收据字段无效或与原始信封不一致")
                broker_key_id = key_id
                trust_registry_version = registry_version
                broker_verified_at = verified_at.astimezone(timezone.utc).isoformat()
            elif receipt is not None:
                conn.rollback()
                raise PermissionError("没有原始签名信封不得接受券商ORDERS验签收据")
            prior = conn.execute("SELECT * FROM lifecycle_authoritative_reports WHERE source_id=? AND account_id=? AND order_id=? AND source_sequence=?",
                                 (source_id, order["account_id"], oid, source_sequence)).fetchone()
            if prior:
                if (prior["payload_sha256"] == digest and prior["signature"] == signature
                        and prior["envelope_sha256"] == envelope_digest):
                    conn.commit()
                    return self._record(conn.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (oid,)).fetchone())
                conn.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                             (order["account_id"], "同一来源序号权威订单报告冲突"))
                self._event(conn, oid, order["account_id"], "AUTHORITATIVE_REPORT_CONFLICT", report_id, {"source_id": source_id, "source_sequence": source_sequence})
                conn.commit()
                raise ValueError("同一来源序号报告内容冲突，账户已锁定")
            nonce_prior = conn.execute("SELECT report_id FROM lifecycle_authoritative_reports WHERE source_id=? AND account_id=? AND nonce=?",
                                       (source_id, order["account_id"], nonce)).fetchone()
            if nonce_prior:
                conn.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                             (order["account_id"], "权威订单报告nonce重复使用"))
                self._event(conn, oid, order["account_id"], "AUTHORITATIVE_REPORT_NONCE_REPLAY", report_id, {"source_id": source_id, "nonce": nonce})
                conn.commit()
                raise ValueError("权威报告nonce重复，账户已锁定")
            # Broker sequence numbers are scoped to (source, account), not to
            # a report table. Fence terminal reports against already-posted fills
            # as well, otherwise a stale cancel acknowledgement could release the
            # remaining reservation after a newer execution report was accepted.
            has_fill_evidence = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='execution_report_evidence'"
            ).fetchone() is not None
            if has_fill_evidence:
                latest = conn.execute(
                    """SELECT MAX(source_sequence) AS n FROM (
                           SELECT source_sequence FROM lifecycle_authoritative_reports
                           WHERE source_id=? AND account_id=?
                           UNION ALL
                           SELECT source_sequence FROM execution_report_evidence
                           WHERE source_id=? AND account_id=?
                       )""",
                    (source_id, order["account_id"], source_id, order["account_id"])).fetchone()["n"]
            else:
                latest = conn.execute(
                    "SELECT MAX(source_sequence) AS n FROM lifecycle_authoritative_reports WHERE source_id=? AND account_id=?",
                    (source_id, order["account_id"])).fetchone()["n"]
            if latest is not None and source_sequence <= latest:
                conn.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                             (order["account_id"], "权威订单报告序号倒退"))
                self._event(conn, oid, order["account_id"], "AUTHORITATIVE_REPORT_OUT_OF_ORDER", report_id, {"source_id": source_id, "source_sequence": source_sequence, "latest_sequence": latest})
                conn.commit()
                raise ValueError("权威订单报告序号倒退，账户已锁定")
            current = conn.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (oid,)).fetchone()
            if current["status"] not in {"CANCEL_PENDING", "UNKNOWN", "ACKNOWLEDGED", "PARTIALLY_FILLED"}:
                # A newly verified broker terminal report that contradicts an
                # already-terminal local state is a reconciliation incident.
                # In particular, a cancel/reject report arriving after a fill
                # must not be silently discarded: the account needs an explicit
                # lock even though the earlier fill transaction committed.
                if (current["status"] in {"FILLED", "CANCELLED", "REJECTED"}
                        and (current["status"] != status
                             or cumulative_filled_quantity != current["filled_quantity"])):
                    reason = "权威终态报告与本地订单终态或累计成交量冲突"
                    conn.execute(
                        "INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) "
                        "ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                        (order["account_id"], reason),
                    )
                    self._event(
                        conn, oid, order["account_id"], "AUTHORITATIVE_TERMINAL_STATE_CONFLICT",
                        report_id, {
                            "reported_status": status,
                            "local_status": current["status"],
                            "reported_cumulative": cumulative_filled_quantity,
                            "ledger_cumulative": current["filled_quantity"],
                            "source_id": source_id,
                            "source_sequence": source_sequence,
                        },
                    )
                    conn.commit()
                    raise ValueError("权威终态报告与本地终态冲突，账户已锁定")
                conn.rollback()
                raise ValueError("当前订单状态不允许权威终态报告")
            # The denormalized order counter is not sufficient evidence by itself:
            # independently sum the immutable fill ledger before trusting the
            # cumulative quantity in a terminal report.
            fill_total_row = conn.execute(
                "SELECT COALESCE(SUM(quantity),0) AS total FROM lifecycle_fills WHERE order_id=?",
                (oid,),
            ).fetchone()
            ledger_fill_total = int(fill_total_row["total"])
            if ledger_fill_total != int(current["filled_quantity"]):
                reason = "订单累计成交计数与逐笔成交账本不一致"
                conn.execute(
                    "INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) "
                    "ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                    (order["account_id"], reason),
                )
                self._event(conn, oid, order["account_id"], "ORDER_FILL_LEDGER_MISMATCH", report_id,
                            {"order_filled_quantity": current["filled_quantity"],
                             "lifecycle_fill_sum": ledger_fill_total})
                conn.commit()
                raise ValueError("订单累计成交计数与逐笔成交账本不一致，账户已锁定")
            if cumulative_filled_quantity != ledger_fill_total:
                conn.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                             (order["account_id"], "权威累计成交量与本地逐笔成交账本不一致"))
                self._event(conn, oid, order["account_id"], "AUTHORITATIVE_FILL_MISMATCH", report_id,
                            {"reported_cumulative": cumulative_filled_quantity, "ledger_cumulative": ledger_fill_total})
                conn.commit()
                raise ValueError("权威报告累计成交量与本地逐笔成交账本不一致；必须先经成交报告协调器入账，账户已锁定")
            reservation = conn.execute("SELECT * FROM reservations WHERE reservation_id=?", (current["reservation_id"],)).fetchone()
            if reservation is None or reservation["status"] in {"CANCELLED", "REJECTED", "COMPLETED"}:
                conn.rollback()
                raise ValueError("预算预留状态不允许终态释放")
            remaining = Decimal(reservation["remaining"])
            for scope, key in (("ACCOUNT", "*"), ("ASSET", reservation["asset_type"]), ("STRATEGY", reservation["strategy_id"])):
                budget = conn.execute("SELECT reserved_amount FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?",
                                      (order["account_id"], scope, key)).fetchone()
                if budget is None or Decimal(budget["reserved_amount"]) < remaining:
                    conn.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                                 (order["account_id"], "权威终态释放时预算账本不一致"))
                    conn.commit()
                    raise RuntimeError("预算账本不足以安全释放，账户已锁定")
                conn.execute("UPDATE budget_limits SET reserved_amount=? WHERE account_id=? AND scope=? AND scope_key=?",
                             (str(Decimal(budget["reserved_amount"]) - remaining), order["account_id"], scope, key))
            conn.execute("UPDATE reservations SET remaining='0',status=? WHERE reservation_id=?", (status, current["reservation_id"]))
            conn.execute("INSERT INTO budget_events(event_type,account_id,reservation_id,idempotency_key,payload) VALUES(?,?,?,?,?)",
                         ("AUTHORITATIVE_TERMINAL_RESERVATION_RELEASED", order["account_id"], current["reservation_id"], report_id,
                          json.dumps({"status": status, "released_remaining": str(remaining), "report_sha256": digest}, sort_keys=True, separators=(",", ":"))))
            conn.execute("""INSERT INTO lifecycle_authoritative_reports(
                report_id,order_id,account_id,source_id,source_sequence,status,
                cumulative_filled_quantity,as_of,nonce,payload_sha256,signature,
                signed_envelope,envelope_sha256,broker_key_id,trust_registry_version,broker_verified_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (report_id, oid, order["account_id"], source_id, source_sequence, status,
                 cumulative_filled_quantity, parsed.astimezone(timezone.utc).isoformat(),
                 nonce, digest, signature, signed_envelope, envelope_digest,
                 broker_key_id, trust_registry_version, broker_verified_at))
            conn.execute("UPDATE lifecycle_orders SET status=?,updated_at=CURRENT_TIMESTAMP WHERE order_id=?", (status, oid))
            self._event(conn, oid, order["account_id"], "AUTHORITATIVE_TERMINAL_CONFIRMED", report_id,
                        {"status": status, "source_id": source_id, "source_sequence": source_sequence,
                         "cumulative_filled_quantity": cumulative_filled_quantity, "report_sha256": digest,
                         "envelope_sha256": envelope_digest, "broker_key_id": broker_key_id,
                         "trust_registry_version": trust_registry_version,
                         "broker_verified_at": broker_verified_at,
                         "released_remaining": str(remaining)})
            conn.commit()
            return self._record(conn.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (oid,)).fetchone())

    def audit_authoritative_reports(self, account_id: str) -> dict:
        """Cross-check immutable terminal-report rows against their append-only events.

        This checks local persistence integrity, not the external truth of a
        broker key registry or the cryptographic validity of a historical report.
        """
        aid = _id(account_id, "account_id")
        differences = []
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM lifecycle_authoritative_reports WHERE account_id=? ORDER BY created_at,report_id",
                (aid,),
            ).fetchall()
            for row in rows:
                expected_id = sha256((
                    row["source_id"] + "|" + row["account_id"] + "|" +
                    row["order_id"] + "|" + str(row["source_sequence"]) + "|" +
                    row["payload_sha256"]
                ).encode()).hexdigest()
                if row["report_id"] != expected_id:
                    differences.append("终态报告身份摘要不匹配:" + row["report_id"])
                if row["signed_envelope"] is not None:
                    raw = row["signed_envelope"]
                    if (not isinstance(raw, bytes) or not raw
                            or row["envelope_sha256"] != sha256(raw).hexdigest()):
                        differences.append("终态报告原始签名信封摘要不匹配:" + row["report_id"])
                    try:
                        verified_at = datetime.fromisoformat(
                            row["broker_verified_at"].replace("Z", "+00:00"))
                        receipt_valid = (
                            isinstance(row["broker_key_id"], str)
                            and bool(row["broker_key_id"].strip())
                            and isinstance(row["trust_registry_version"], int)
                            and not isinstance(row["trust_registry_version"], bool)
                            and row["trust_registry_version"] > 0
                            and verified_at.tzinfo is not None
                            and verified_at.utcoffset() is not None
                        )
                    except (AttributeError, TypeError, ValueError):
                        receipt_valid = False
                    if not receipt_valid:
                        differences.append("终态报告券商验签收据缺失或无效:" + row["report_id"])
                elif any(row[field] is not None for field in (
                        "envelope_sha256", "broker_key_id",
                        "trust_registry_version", "broker_verified_at")):
                    differences.append("无原始信封却存在终态验签收据:" + row["report_id"])

                order_row = conn.execute(
                    "SELECT filled_quantity FROM lifecycle_orders WHERE order_id=? AND account_id=?",
                    (row["order_id"], aid),
                ).fetchone()
                fill_sum_row = conn.execute(
                    "SELECT COALESCE(SUM(quantity),0) AS total FROM lifecycle_fills WHERE order_id=?",
                    (row["order_id"],),
                ).fetchone()
                if (order_row is None or fill_sum_row is None
                        or int(order_row["filled_quantity"]) != int(fill_sum_row["total"])
                        or int(row["cumulative_filled_quantity"]) != int(fill_sum_row["total"])):
                    differences.append("终态报告累计成交量与订单/逐笔成交账本不一致:" + row["report_id"])

                event = conn.execute(
                    """SELECT payload FROM lifecycle_events
                       WHERE account_id=? AND event_type='AUTHORITATIVE_TERMINAL_CONFIRMED'
                         AND event_key=? ORDER BY event_id DESC LIMIT 1""",
                    (aid, row["report_id"]),
                ).fetchone()
                if event is None:
                    differences.append("终态报告缺少不可变确认事件:" + row["report_id"])
                else:
                    try:
                        payload = json.loads(event["payload"])
                        expected = {
                            "status": row["status"],
                            "source_id": row["source_id"],
                            "source_sequence": row["source_sequence"],
                            "cumulative_filled_quantity": row["cumulative_filled_quantity"],
                            "report_sha256": row["payload_sha256"],
                            "envelope_sha256": row["envelope_sha256"],
                            "broker_key_id": row["broker_key_id"],
                            "trust_registry_version": row["trust_registry_version"],
                            "broker_verified_at": row["broker_verified_at"],
                        }
                        if any(payload.get(key) != value for key, value in expected.items()):
                            differences.append("终态报告与不可变事件证据不一致:" + row["report_id"])
                    except (TypeError, ValueError):
                        differences.append("终态报告不可变事件格式无效:" + row["report_id"])

            locked = False
            if differences:
                conn.execute("BEGIN IMMEDIATE")
                reason = "终态报告持久化证据审计不一致"
                conn.execute(
                    """INSERT INTO reconciliation_locks(account_id,locked,reason)
                       VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET
                       locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP""",
                    (aid, reason),
                )
                event_key = sha256((aid + "|" + "|".join(differences)).encode()).hexdigest()
                self._event(conn, "", aid, "AUTHORITATIVE_REPORT_AUDIT_MISMATCH",
                            event_key, {"differences": differences})
                conn.commit()
                locked = True
            else:
                lock = conn.execute(
                    "SELECT locked FROM reconciliation_locks WHERE account_id=?", (aid,)
                ).fetchone()
                locked = bool(lock and lock["locked"])
        return {"status": "MISMATCH" if differences else "PASS",
                "locked": locked, "differences": differences,
                "reports_checked": len(rows)}

    def list_events(self, order_id: str) -> tuple[dict, ...]:
        oid = _id(order_id, "order_id")
        with self._session() as conn:
            rows = conn.execute("SELECT * FROM lifecycle_events WHERE order_id=? ORDER BY event_id", (oid,)).fetchall()
        return tuple({**dict(r), "payload": json.loads(r["payload"])} for r in rows)

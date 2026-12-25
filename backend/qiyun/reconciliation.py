"""Evidence-bound paper reconciliation and fail-closed account trading locks.

This module defines a broker-adapter contract and deterministic HMAC fixture
verifier. It does not connect to a broker. HMAC fixture keys are test-only and
are not a production identity/signature trust root.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import uuid
from typing import Mapping, Protocol

_REPORTS = {"ORDERS", "FILLS", "POSITIONS", "CASH"}


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 256:
        raise ValueError(f"{name}不能为空且长度不得超过256")
    return value.strip()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _snapshot_row(row: sqlite3.Row) -> dict:
    """Normalize binary evidence to a collision-resistant digest for JSON fingerprints."""
    result = dict(row)
    for field, value in tuple(result.items()):
        if isinstance(value, (bytes, bytearray, memoryview)):
            raw = bytes(value)
            result[field] = {
                "$binary_sha256": sha256(raw).hexdigest(),
                "$binary_length": len(raw),
            }
    return result


class EvidenceVerifier(Protocol):
    """Independent broker-source verifier required by reconciliation.

    Implementations must authenticate the source identity, enforce the
    account/source/report scope, validate the signed canonical report, and
    consult current key trust/revocation state on every call. Production
    implementations must use independently governed asymmetric keys; the
    repository's HMAC fixture is test-only.
    """

    def verify(
        self, *, source_id: str, account_id: str, report_type: str,
        as_of: str, sequence: int, payload: Mapping[str, object],
        signature: str,
    ) -> bool:
        """Return literal True only for a currently trusted, correctly signed report."""


class ApprovalVerifier(Protocol):
    """Verifies independently authenticated human approval assertions."""
    def verify(self, *, approver_id: str, message: bytes, signature: str) -> bool: ...


@dataclass(frozen=True)
class ReconciliationResult:
    account_id: str
    status: str
    differences: tuple[str, ...]
    report_hashes: tuple[str, ...]
    locked: bool


class ReconciliationEngine:
    """SQLite paper reconciliation. Missing/stale/unauthenticated data fails closed."""

    def __init__(self, database: str | Path, verifier: EvidenceVerifier, *, approval_verifier: ApprovalVerifier | None = None, timeout: float = 10.0, max_report_age_seconds: int = 300, max_report_skew_seconds: int = 30, required_sources: Mapping[str, str] | None = None, clock=None):
        self.database = str(database)
        self.verifier = verifier
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        if not callable(self.clock):
            raise ValueError("clock必须可调用")
        self.approval_verifier = approval_verifier
        for name, value in (("max_report_age_seconds", max_report_age_seconds),
                            ("max_report_skew_seconds", max_report_skew_seconds)):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name}必须为正整数")
        self.max_report_age_seconds = max_report_age_seconds
        self.max_report_skew_seconds = max_report_skew_seconds
        if required_sources is not None:
            if not isinstance(required_sources, Mapping) or set(required_sources) != _REPORTS:
                raise ValueError("required_sources必须明确配置四类报告来源")
            self.required_sources = {kind: _text(source, f"{kind} source") for kind, source in required_sources.items()}
        else:
            self.required_sources = None
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout必须为正数")
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._session() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reconciliation_reports(
                    report_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, account_id TEXT NOT NULL,
                    report_type TEXT NOT NULL CHECK(report_type IN ('ORDERS','FILLS','POSITIONS','CASH')),
                    as_of TEXT NOT NULL, sequence INTEGER NOT NULL CHECK(sequence >= 0),
                    payload TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
                    signature TEXT NOT NULL, verified INTEGER NOT NULL CHECK(verified=1),
                    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(source_id, account_id, report_type, sequence)
                );
                CREATE TABLE IF NOT EXISTS reconciliation_locks(
                    account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                    reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS risk_control_locks(
                    account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                    reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS reconciliation_runs(
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                    status TEXT NOT NULL, differences TEXT NOT NULL, report_hashes TEXT NOT NULL,
                    local_ledger_sha256 TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS reconciliation_reports_no_update BEFORE UPDATE ON reconciliation_reports
                BEGIN SELECT RAISE(ABORT, 'reconciliation reports are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS reconciliation_reports_no_delete BEFORE DELETE ON reconciliation_reports
                BEGIN SELECT RAISE(ABORT, 'reconciliation reports are immutable'); END;
                CREATE TABLE IF NOT EXISTS unlock_requests(
                    request_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                    report_hashes TEXT NOT NULL, local_ledger_sha256 TEXT, status TEXT NOT NULL CHECK(status IN ('PENDING','APPROVED','REJECTED')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, completed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS unlock_approvals(
                    request_id TEXT NOT NULL REFERENCES unlock_requests(request_id),
                    approver_id TEXT NOT NULL, signature TEXT NOT NULL,
                    signed_payload_sha256 TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(request_id, approver_id)
                );
                CREATE TABLE IF NOT EXISTS reconciliation_audit_events(
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                    request_id TEXT, event_type TEXT NOT NULL, actor_id TEXT NOT NULL,
                    payload TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TRIGGER IF NOT EXISTS unlock_approvals_no_update BEFORE UPDATE ON unlock_approvals
                BEGIN SELECT RAISE(ABORT, 'unlock approvals are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS unlock_approvals_no_delete BEFORE DELETE ON unlock_approvals
                BEGIN SELECT RAISE(ABORT, 'unlock approvals are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS reconciliation_audit_events_no_update BEFORE UPDATE ON reconciliation_audit_events
                BEGIN SELECT RAISE(ABORT, 'reconciliation audit events are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS reconciliation_audit_events_no_delete BEFORE DELETE ON reconciliation_audit_events
                BEGIN SELECT RAISE(ABORT, 'reconciliation audit events are immutable'); END;
            """)
            for table in ("reconciliation_runs","unlock_requests"):
                cols={r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                if "local_ledger_sha256" not in cols:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN local_ledger_sha256 TEXT")

    def _session(self):
        db = sqlite3.connect(self.database, timeout=10.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA busy_timeout=10000")
        return _Connection(db)

    def import_report(self, *, source_id: str, account_id: str, report_type: str,
                      as_of: str, sequence: int, payload: Mapping, signature: str) -> str:
        source_id, account_id = _text(source_id, "source_id"), _text(account_id, "account_id")
        if report_type not in _REPORTS:
            raise ValueError("report_type无效")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise ValueError("sequence必须为非负整数")
        try:
            parsed = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            raise ValueError("as_of必须为ISO-8601时间") from None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("as_of必须包含时区")
        if parsed.astimezone(timezone.utc) > self.clock().astimezone(timezone.utc):
            raise ValueError("未来时间戳报告拒绝导入")
        if not isinstance(payload, Mapping):
            raise ValueError("payload必须为对象")
        encoded = _canonical(payload)
        digest = sha256(encoded.encode()).hexdigest()
        try:
            verified = self.verifier.verify(
                source_id=source_id, account_id=account_id, report_type=report_type,
                as_of=as_of, sequence=sequence, payload=payload, signature=signature,
            )
        except Exception:
            # A broken/unavailable verifier is an authentication failure, not
            # permission to continue. Keep the public error deterministic and
            # do not leak verifier/backend exception details into callers.
            self.lock_account(account_id, "证据来源验证器异常")
            raise ValueError("报告来源验证失败，账户已锁定") from None
        if verified is not True:
            # Require the literal bool singleton: truthy integers, strings,
            # mocks, and other accidental return values are not attestations.
            self.lock_account(account_id, "证据来源认证失败")
            raise ValueError("报告签名/来源认证失败，账户已锁定")
        report_id = sha256(f"{source_id}|{account_id}|{report_type}|{sequence}|{digest}".encode()).hexdigest()
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM reconciliation_reports WHERE source_id=? AND account_id=? AND report_type=? AND sequence=?",
                               (source_id, account_id, report_type, sequence)).fetchone()
            if prior:
                if prior["payload_sha256"] != digest or prior["signature"] != signature:
                    db.rollback(); self.lock_account(account_id, "同序号报告内容冲突")
                    raise ValueError("同一来源序号报告内容冲突，账户已锁定")
                db.commit(); return prior["report_id"]
            latest = db.execute("SELECT MAX(sequence) AS n FROM reconciliation_reports WHERE source_id=? AND account_id=? AND report_type=?",
                                (source_id, account_id, report_type)).fetchone()["n"]
            if latest is not None and sequence < latest:
                db.rollback(); self.lock_account(account_id, "检测到乱序/过期报告")
                raise ValueError("报告序号倒退，账户已锁定")
            db.execute("INSERT INTO reconciliation_reports(report_id,source_id,account_id,report_type,as_of,sequence,payload,payload_sha256,signature,verified) VALUES(?,?,?,?,?,?,?,?,?,1)",
                       (report_id, source_id, account_id, report_type, as_of, sequence, encoded, digest, signature))
            db.commit()
        return report_id

    def lock_account(self, account_id: str, reason: str) -> None:
        account_id, reason = _text(account_id, "account_id"), _text(reason, "reason")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                       (account_id, reason))
            db.commit()

    def is_locked(self, account_id: str) -> bool:
        account_id = _text(account_id, "account_id")
        with self._session() as db:
            reconciliation = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (account_id,)).fetchone()
            risk = db.execute("SELECT locked FROM risk_control_locks WHERE account_id=?", (account_id,)).fetchone()
        return bool((reconciliation and reconciliation["locked"]) or (risk and risk["locked"]))

    @staticmethod
    def _valid_report_payload(kind: str, payload: object) -> bool:
        if not isinstance(payload, Mapping):
            return False
        if kind in {"ORDERS", "FILLS"}:
            key = "orders" if kind == "ORDERS" else "fills"
            return isinstance(payload.get(key), list) and all(isinstance(item, Mapping) for item in payload[key])
        if kind == "POSITIONS":
            positions = payload.get("positions")
            if not isinstance(positions, Mapping):
                return False
            try:
                for instrument, quantity in positions.items():
                    if not isinstance(instrument, str) or not instrument.strip():
                        return False
                    if isinstance(quantity, bool) or not isinstance(quantity, (int, float, Decimal)):
                        return False
                    value = Decimal(str(quantity))
                    if not value.is_finite() or value < 0:
                        return False
            except (InvalidOperation, ValueError):
                return False
            return True
        if kind == "CASH":
            try:
                cash = Decimal(str(payload.get("cash")))
                return cash.is_finite() and cash >= 0
            except (InvalidOperation, ValueError):
                return False
        return False


    @staticmethod
    def _local_ledger_snapshot(db: sqlite3.Connection, account_id: str) -> tuple[dict, str]:
        """Deterministic account-scoped PAPER ledger snapshot; caller must hold transaction."""
        required = {"accounting_accounts","accounting_lots","accounting_fills","accounting_events",
                    "lifecycle_orders","lifecycle_fills","lifecycle_events",
                    "lifecycle_authoritative_reports","fill_snapshot_nonces",
                    "reconciliation_locks","budget_limits","reservations","fills",
                    "budget_releases","budget_events","unified_fill_commits","fill_portfolio_risk_evidence",
                    "execution_report_evidence","execution_report_quarantine","risk_control_locks","risk_control_events"}
        existing = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = sorted(required-existing)
        if missing:
            raise ValueError("缺少统一本地账本表:"+",".join(missing))
        acct = db.execute("SELECT * FROM accounting_accounts WHERE account_id=?", (account_id,)).fetchone()
        if acct is None:
            raise ValueError("本地会计账户未初始化")
        snap = {"account":_snapshot_row(acct)}
        queries = {
            "accounting_lots":("SELECT * FROM accounting_lots WHERE account_id=? ORDER BY lot_id",(account_id,)),
            "accounting_fills":("SELECT * FROM accounting_fills WHERE account_id=? ORDER BY fill_id",(account_id,)),
            "accounting_events":("SELECT * FROM accounting_events WHERE account_id=? ORDER BY event_id",(account_id,)),
            "lifecycle_orders":("SELECT * FROM lifecycle_orders WHERE account_id=? ORDER BY order_id",(account_id,)),
            "lifecycle_fills":("SELECT * FROM lifecycle_fills WHERE order_id IN (SELECT order_id FROM lifecycle_orders WHERE account_id=?) ORDER BY fill_id",(account_id,)),
            "lifecycle_events":("SELECT * FROM lifecycle_events WHERE account_id=? ORDER BY event_id",(account_id,)),
            "lifecycle_authoritative_reports":("SELECT * FROM lifecycle_authoritative_reports WHERE account_id=? ORDER BY report_id",(account_id,)),
            "reconciliation_locks":("SELECT * FROM reconciliation_locks WHERE account_id=?",(account_id,)),
            "budget_limits":("SELECT * FROM budget_limits WHERE account_id=? ORDER BY scope,scope_key",(account_id,)),
            "reservations":("SELECT * FROM reservations WHERE account_id=? ORDER BY reservation_id",(account_id,)),
            "fills":("SELECT * FROM fills WHERE reservation_id IN (SELECT reservation_id FROM reservations WHERE account_id=?) ORDER BY fill_id",(account_id,)),
            "budget_releases":("SELECT * FROM budget_releases WHERE reservation_id IN (SELECT reservation_id FROM reservations WHERE account_id=?) ORDER BY release_id",(account_id,)),
            "budget_events":("SELECT * FROM budget_events WHERE account_id=? ORDER BY event_id",(account_id,)),
            "unified_fill_commits":("SELECT * FROM unified_fill_commits WHERE order_id IN (SELECT order_id FROM lifecycle_orders WHERE account_id=?) ORDER BY fill_id",(account_id,)),
            "fill_portfolio_risk_evidence":("SELECT * FROM fill_portfolio_risk_evidence WHERE account_id=? ORDER BY fill_id",(account_id,)),
            "execution_report_evidence":("SELECT * FROM execution_report_evidence WHERE account_id=? ORDER BY fill_id",(account_id,)),
            "fill_snapshot_nonces":("SELECT * FROM fill_snapshot_nonces WHERE account_id=? ORDER BY nonce",(account_id,)),
            "execution_report_quarantine":("SELECT * FROM execution_report_quarantine WHERE account_id=? ORDER BY quarantine_id",(account_id,)),
            "risk_control_locks":("SELECT * FROM risk_control_locks WHERE account_id=?",(account_id,)),
            "risk_control_events":("SELECT * FROM risk_control_events WHERE account_id=? ORDER BY event_id",(account_id,)),
        }
        for name,(sql,args) in queries.items():
            snap[name]=[_snapshot_row(r) for r in db.execute(sql,args).fetchall()]
        cash=Decimal(str(acct["cash"]))
        if not cash.is_finite() or cash<0: raise ValueError("本地现金账本数值无效")
        positions={}
        for lot in snap["accounting_lots"]:
            if isinstance(lot["quantity"],bool) or not isinstance(lot["quantity"],int) or lot["quantity"]<=0:
                raise ValueError("本地持仓账本数量无效")
            positions[lot["instrument"]]=positions.get(lot["instrument"],0)+lot["quantity"]
        state={"cash":format(cash.normalize(),"f"),"positions":dict(sorted(positions.items()))}
        return state,sha256(_canonical(snap).encode("utf-8")).hexdigest()

    def reconcile(self, *, account_id: str, paper_snapshot: Mapping | None = None) -> ReconciliationResult:
        account_id = _text(account_id, "account_id")
        required = ("ORDERS", "FILLS", "POSITIONS", "CASH")
        differences: list[str] = []
        hashes: list[str] = []
        report_times = []
        local_state = None
        local_digest = None
        if self.required_sources is None:
            # An authenticated signature alone does not establish that the
            # source is the account's authoritative broker/data source.
            # Reconciliation may inspect reports, but must never PASS or
            # unlock an account without an explicit four-book source pin.
            differences.append("未配置ORDERS/FILLS/POSITIONS/CASH四类权威报告来源策略")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            reports = {}
            for kind in required:
                if self.required_sources is None:
                    row = db.execute(
                        "SELECT * FROM reconciliation_reports WHERE account_id=? AND report_type=? "
                        "ORDER BY sequence DESC LIMIT 1", (account_id, kind)
                    ).fetchone()
                else:
                    # Sequence numbers are scoped to a source stream. Never let a
                    # higher sequence from a non-authoritative source eclipse the
                    # configured source's latest report.
                    row = db.execute(
                        "SELECT * FROM reconciliation_reports WHERE account_id=? AND report_type=? "
                        "AND source_id=? ORDER BY sequence DESC LIMIT 1",
                        (account_id, kind, self.required_sources[kind]),
                    ).fetchone()
                if row is None:
                    foreign = None
                    if self.required_sources is not None:
                        foreign = db.execute(
                            "SELECT source_id FROM reconciliation_reports WHERE account_id=? "
                            "AND report_type=? ORDER BY imported_at DESC LIMIT 1",
                            (account_id, kind),
                        ).fetchone()
                    if foreign is not None:
                        differences.append(f"{kind}报告来源不符合账户数据源策略")
                    else:
                        differences.append(f"缺少{kind}对账报告")
                else:
                    parsed_as_of = datetime.fromisoformat(row["as_of"].replace("Z", "+00:00")).astimezone(timezone.utc)
                    age = (self.clock().astimezone(timezone.utc) - parsed_as_of).total_seconds()
                    if age < 0 or age > self.max_report_age_seconds:
                        differences.append(f"{kind}报告超出有效时间窗口")
                    report_times.append(parsed_as_of)
                    payload = json.loads(row["payload"])
                    if not self._valid_report_payload(kind, payload):
                        differences.append(f"{kind}报告数据结构或数值无效")
                    reports[kind] = payload
                    # Bind approvals to the complete signed evidence envelope, not merely payload bytes.
                    envelope = {"source_id": row["source_id"], "account_id": row["account_id"],
                                "report_type": row["report_type"], "as_of": row["as_of"],
                                "sequence": row["sequence"], "payload_sha256": row["payload_sha256"],
                                "signature": row["signature"]}
                    hashes.append(sha256(_canonical(envelope).encode()).hexdigest())
            if len(report_times) > 1 and (max(report_times) - min(report_times)).total_seconds() > self.max_report_skew_seconds:
                differences.append("四类账户报告时间跨度超过允许偏差")
            if "ORDERS" in reports:
                local = [dict(r) for r in db.execute("SELECT order_id,client_order_id,instrument,side,quantity,filled_quantity,status,policy_id,policy_version,policy_sha256 FROM lifecycle_orders WHERE account_id=? ORDER BY order_id", (account_id,)).fetchall()]
                if _canonical(sorted(local, key=lambda x: x["order_id"])) != _canonical(sorted(reports["ORDERS"].get("orders", []), key=lambda x: x.get("order_id", ""))):
                    differences.append("订单状态/数量与独立订单报告不一致")
            if "FILLS" in reports:
                local = [dict(r) for r in db.execute("SELECT fill_id,order_id,quantity,risk_amount,payload_sha256 FROM lifecycle_fills WHERE order_id IN (SELECT order_id FROM lifecycle_orders WHERE account_id=?) ORDER BY fill_id", (account_id,)).fetchall()]
                if _canonical(sorted(local, key=lambda x: x["fill_id"])) != _canonical(sorted(reports["FILLS"].get("fills", []), key=lambda x: x.get("fill_id", ""))):
                    differences.append("成交记录与独立成交报告不一致")
            try:
                local_state, local_digest = self._local_ledger_snapshot(db, account_id)
            except (sqlite3.Error, ValueError, InvalidOperation, KeyError) as exc:
                differences.append(f"本地统一账本不可用，禁止PASS:{exc}")
            if local_state is not None:
                # A quarantine row is unresolved broker evidence, even when a
                # selected snapshot happens to omit that execution. UNKNOWN
                # reservations likewise represent contingent exposure and may
                # never be treated as reconciled/releasable capacity.
                quarantined = db.execute(
                    "SELECT COUNT(*) FROM execution_report_quarantine WHERE account_id=?",
                    (account_id,),
                ).fetchone()[0]
                if quarantined:
                    differences.append(f"存在{quarantined}笔未解决的券商成交隔离证据，禁止PASS和解锁")
                unknown_reservations = db.execute(
                    "SELECT COUNT(*) FROM reservations WHERE account_id=? AND status='UNKNOWN'",
                    (account_id,),
                ).fetchone()[0]
                if unknown_reservations:
                    differences.append(f"存在{unknown_reservations}笔UNKNOWN风险预留，禁止PASS和解锁")
                if "POSITIONS" in reports and _canonical(reports["POSITIONS"].get("positions")) != _canonical(local_state["positions"]):
                    differences.append("positions与持久化本地会计账本不一致")
                if "CASH" in reports:
                    try:
                        cash_value = format(Decimal(str(reports["CASH"].get("cash"))).normalize(), "f")
                        if cash_value != local_state["cash"]:
                            differences.append("cash与持久化本地会计账本不一致")
                    except (InvalidOperation, ValueError):
                        differences.append("独立现金报告数值无效")
            # Internal hierarchical budget invariant: totals must remain finite/nonnegative.
            budget_rows = db.execute("SELECT scope,scope_key,limit_amount,reserved_amount,committed_amount FROM budget_limits WHERE account_id=?", (account_id,)).fetchall()
            if not budget_rows:
                differences.append("缺少中央风险预算账本")
            for row in budget_rows:
                try:
                    limit, reserved, committed = map(Decimal, (row["limit_amount"], row["reserved_amount"], row["committed_amount"]))
                    if not all(x.is_finite() for x in (limit, reserved, committed)) or min(limit, reserved, committed) < 0 or reserved + committed > limit:
                        differences.append(f"预算账本超限或数值无效:{row['scope']}:{row['scope_key']}")
                except (InvalidOperation, ValueError):
                    differences.append(f"预算账本数值不可解析:{row['scope']}:{row['scope_key']}")
            status = "PASS" if not differences and local_digest else "MISMATCH"
            if status != "PASS":
                db.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                           (account_id, ";".join(differences) or "本地账本指纹缺失"))
            db.execute("INSERT INTO reconciliation_runs(account_id,status,differences,report_hashes,local_ledger_sha256) VALUES(?,?,?,?,?)",
                       (account_id, status, _canonical(differences), _canonical(hashes), local_digest))
            db.commit()
        locked = self.is_locked(account_id)
        return ReconciliationResult(account_id, status, tuple(differences), tuple(hashes), locked)


    @staticmethod
    def approval_message(*, request_id: str, account_id: str, report_hashes: str, local_ledger_sha256: str, approver_id: str) -> bytes:
        return _canonical({"action": "UNLOCK_ACCOUNT", "request_id": request_id,
                           "account_id": account_id, "report_hashes": report_hashes,
                           "local_ledger_sha256": local_ledger_sha256, "approver_id": approver_id}).encode()

    def request_unlock(self, *, account_id: str) -> str:
        """Create a two-person request bound to the current local-ledger fingerprint."""
        account_id = _text(account_id, "account_id")
        request_id = str(uuid.uuid4())
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            lock = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (account_id,)).fetchone()
            risk_lock = db.execute("SELECT locked FROM risk_control_locks WHERE account_id=?", (account_id,)).fetchone()
            if risk_lock and risk_lock["locked"]:
                db.rollback(); raise PermissionError("账户仍处于独立风险控制冻结，不能通过对账审批解除")
            if not lock or not lock["locked"]:
                db.rollback(); raise ValueError("账户未锁定，无需解锁审批")
            run = db.execute("SELECT status,report_hashes,local_ledger_sha256 FROM reconciliation_runs WHERE account_id=? ORDER BY run_id DESC LIMIT 1", (account_id,)).fetchone()
            if not run or run["status"] != "PASS" or not run["local_ledger_sha256"]:
                db.rollback(); raise ValueError("必须先完成绑定本地账本指纹的PASS对账，方可申请解锁")
            try:
                _, digest = self._local_ledger_snapshot(db, account_id)
            except (sqlite3.Error, ValueError, InvalidOperation, KeyError) as exc:
                db.rollback(); raise ValueError(f"本地账本不可验证，拒绝解锁:{exc}") from None
            if digest != run["local_ledger_sha256"]:
                db.rollback(); raise ValueError("PASS对账后本地账本已变化，解锁申请拒绝")
            db.execute("INSERT INTO unlock_requests(request_id,account_id,report_hashes,local_ledger_sha256,status) VALUES(?,?,?,?, 'PENDING')",
                       (request_id, account_id, run["report_hashes"], digest))
            db.execute("INSERT INTO reconciliation_audit_events(account_id,request_id,event_type,actor_id,payload) VALUES(?,?, 'UNLOCK_REQUESTED','SYSTEM',?)",
                       (account_id, request_id, _canonical({"report_hashes": run["report_hashes"], "local_ledger_sha256": digest})))
            db.commit()
        return request_id

    def approve_unlock(self, *, request_id: str, approver_id: str, signature: str) -> bool:
        """Record one independently signed approval; returns True only when unlocked.

        Two distinct approver identities are required. No identity provider is
        bundled; production deployment must inject a managed, independently
        administered asymmetric-signature verifier and enforce role separation.
        """
        request_id, approver_id = _text(request_id, "request_id"), _text(approver_id, "approver_id")
        if self.approval_verifier is None:
            raise PermissionError("未配置审批身份验证器，拒绝解锁")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            request = db.execute("SELECT * FROM unlock_requests WHERE request_id=?", (request_id,)).fetchone()
            if request is None:
                db.rollback(); raise KeyError("解锁申请不存在")
            if request["status"] != "PENDING":
                db.rollback(); raise ValueError("解锁申请不处于PENDING状态")
            message = self.approval_message(request_id=request_id, account_id=request["account_id"],
                                            report_hashes=request["report_hashes"], local_ledger_sha256=request["local_ledger_sha256"], approver_id=approver_id)
            if not self.approval_verifier.verify(approver_id=approver_id, message=message, signature=signature):
                db.rollback(); raise PermissionError("审批人身份/签名验证失败")
            duplicate = db.execute("SELECT 1 FROM unlock_approvals WHERE request_id=? AND approver_id=?", (request_id, approver_id)).fetchone()
            if duplicate:
                db.rollback(); raise ValueError("同一审批人不能重复计票")
            db.execute("INSERT INTO unlock_approvals(request_id,approver_id,signature,signed_payload_sha256) VALUES(?,?,?,?)",
                       (request_id, approver_id, signature, sha256(message).hexdigest()))
            db.execute("INSERT INTO reconciliation_audit_events(account_id,request_id,event_type,actor_id,payload) VALUES(?,?, 'UNLOCK_APPROVAL_RECORDED',?,?)",
                       (request["account_id"], request_id, approver_id, _canonical({"signed_payload_sha256": sha256(message).hexdigest()})))
            approvers = db.execute("SELECT approver_id FROM unlock_approvals WHERE request_id=?", (request_id,)).fetchall()
            if len({r["approver_id"] for r in approvers}) < 2:
                db.commit(); return False
            # Revalidate every stored human approval against current identity/key
            # trust at the final decision point. A first approver's key or role
            # may have been revoked while the second approval was pending.
            approval_rows = db.execute(
                "SELECT approver_id,signature FROM unlock_approvals WHERE request_id=? ORDER BY approver_id",
                (request_id,),
            ).fetchall()
            approvals_trusted_now = True
            for approval in approval_rows:
                approval_message = self.approval_message(
                    request_id=request_id, account_id=request["account_id"],
                    report_hashes=request["report_hashes"],
                    local_ledger_sha256=request["local_ledger_sha256"],
                    approver_id=approval["approver_id"],
                )
                try:
                    trusted_approval = self.approval_verifier.verify(
                        approver_id=approval["approver_id"],
                        message=approval_message,
                        signature=approval["signature"],
                    )
                except Exception:
                    trusted_approval = False
                if trusted_approval is not True:
                    approvals_trusted_now = False
                    break
            if not approvals_trusted_now:
                db.execute(
                    "UPDATE unlock_requests SET status='REJECTED',completed_at=CURRENT_TIMESTAMP WHERE request_id=?",
                    (request_id,),
                )
                db.execute(
                    "INSERT INTO reconciliation_audit_events(account_id,request_id,event_type,actor_id,payload) VALUES(?,?, 'UNLOCK_REJECTED_APPROVER_TRUST','SYSTEM',?)",
                    (request["account_id"], request_id,
                     _canonical({"approvers": sorted(r["approver_id"] for r in approvers)})),
                )
                db.commit()
                return False
            # Re-check latest reconciliation and report set under the same write lock.
            latest = db.execute("SELECT status,report_hashes,local_ledger_sha256 FROM reconciliation_runs WHERE account_id=? ORDER BY run_id DESC LIMIT 1", (request["account_id"],)).fetchone()
            lock = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (request["account_id"],)).fetchone()
            risk_lock = db.execute("SELECT locked FROM risk_control_locks WHERE account_id=?", (request["account_id"],)).fetchone()
            current_hashes = []
            current_times = []
            stale_or_wrong_source = False
            now = self.clock().astimezone(timezone.utc)
            for report_type in ("ORDERS", "FILLS", "POSITIONS", "CASH"):
                report = db.execute("SELECT source_id,account_id,report_type,as_of,sequence,payload,payload_sha256,signature FROM reconciliation_reports WHERE account_id=? AND report_type=? ORDER BY sequence DESC LIMIT 1",
                                    (request["account_id"], report_type)).fetchone()
                if report is None:
                    current_hashes = []
                    stale_or_wrong_source = True
                    break
                # Revalidate the source signature and current trust/key status at
                # final approval, not only when the immutable report was imported.
                # A revoked source key or changed trust registry must stop unlock.
                try:
                    persisted_payload = json.loads(report["payload"])
                    trusted_now = self.verifier.verify(
                        source_id=report["source_id"], account_id=report["account_id"],
                        report_type=report["report_type"], as_of=report["as_of"],
                        sequence=report["sequence"], payload=persisted_payload,
                        signature=report["signature"])
                except Exception:
                    trusted_now = False
                if trusted_now is not True:
                    stale_or_wrong_source = True
                report_time = datetime.fromisoformat(report["as_of"].replace("Z", "+00:00")).astimezone(timezone.utc)
                age = (now - report_time).total_seconds()
                if age < 0 or age > self.max_report_age_seconds:
                    stale_or_wrong_source = True
                if self.required_sources is not None and report["source_id"] != self.required_sources[report_type]:
                    stale_or_wrong_source = True
                current_times.append(report_time)
                envelope = {"source_id": report["source_id"], "account_id": report["account_id"],
                            "report_type": report["report_type"], "as_of": report["as_of"],
                            "sequence": report["sequence"], "payload_sha256": report["payload_sha256"],
                            "signature": report["signature"]}
                current_hashes.append(sha256(_canonical(envelope).encode()).hexdigest())
            if len(current_times) == 4 and (max(current_times) - min(current_times)).total_seconds() > self.max_report_skew_seconds:
                stale_or_wrong_source = True
            current_hashes_json = _canonical(current_hashes)
            try:
                _, current_digest = self._local_ledger_snapshot(db, request["account_id"])
            except (sqlite3.Error, ValueError, InvalidOperation, KeyError):
                current_digest = None
            if (not latest or latest["status"] != "PASS" or latest["report_hashes"] != request["report_hashes"]
                    or current_hashes_json != request["report_hashes"]
                    or not request["local_ledger_sha256"]
                    or latest["local_ledger_sha256"] != request["local_ledger_sha256"]
                    or current_digest != request["local_ledger_sha256"]
                    or not lock or not lock["locked"]
                    or (risk_lock is not None and risk_lock["locked"])):
                db.rollback(); raise ValueError("对账证据已变化或账户锁状态异常，解锁申请失效")
            if stale_or_wrong_source:
                db.execute("UPDATE unlock_requests SET status='REJECTED',completed_at=CURRENT_TIMESTAMP WHERE request_id=?", (request_id,))
                db.execute("INSERT INTO reconciliation_audit_events(account_id,request_id,event_type,actor_id,payload) VALUES(?,?, 'UNLOCK_REJECTED_STALE_EVIDENCE','SYSTEM',?)",
                           (request["account_id"], request_id, _canonical({"report_hashes": request["report_hashes"]})))
                db.commit()
                return False
            db.execute("UPDATE reconciliation_locks SET locked=0,reason='双人审批解锁',updated_at=CURRENT_TIMESTAMP WHERE account_id=?", (request["account_id"],))
            db.execute("UPDATE unlock_requests SET status='APPROVED',completed_at=CURRENT_TIMESTAMP WHERE request_id=?", (request_id,))
            db.execute("INSERT INTO reconciliation_audit_events(account_id,request_id,event_type,actor_id,payload) VALUES(?,?, 'ACCOUNT_UNLOCKED','SYSTEM',?)",
                       (request["account_id"], request_id, _canonical({"approvers": sorted(r["approver_id"] for r in approvers), "report_hashes": request["report_hashes"]})))
            db.commit()
            return True


class _Connection:
    def __init__(self, db): self.db = db
    def __enter__(self): return self.db
    def __exit__(self, typ, value, tb): self.db.close()

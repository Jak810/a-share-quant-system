"""Single-transaction paper fill coordinator spanning budget, order and accounting.

All component ledgers MUST use the same SQLite database path. This is a
single-host reference implementation, not a distributed/HA transaction system.
No broker connectivity or live order submission is provided.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import math
import time

from .risk_controlled_orders import (
    PortfolioSnapshot, PortfolioSnapshotVerifier, PortfolioRiskInputs, snapshot_content_sha256,
)
from .unified_portfolio_risk import assess_unified_portfolio_risk

from .accounting_ledger import PersistentPaperAccountingLedger
from .accounting_event_contract import AccountingEventEnvelope, verify_dual_approval, verify_source_evidence
from .order_lifecycle import OrderLifecycleLedger
from .risk_budget import RiskBudgetLedger
from .execution_evidence import (ExecutionReport, ExecutionReportVerifier, verify_execution_report, execution_report_payload)


def _decimal(value, field, *, positive=False, nonnegative=False):
    if isinstance(value, bool):
        raise ValueError(f"{field}必须为有限数值")
    try:
        out = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field}必须为有限数值") from None
    if not out.is_finite() or (positive and out <= 0) or (nonnegative and out < 0):
        raise ValueError(f"{field}数值范围无效")
    return out


class UnifiedFillCoordinator:
    """Post one paper fill atomically to order, budget, cash and position books."""

    def __init__(self, database: str | Path, *, risk_revaluation_service=None,
                 fill_snapshot_verifier: PortfolioSnapshotVerifier | None = None,
                 execution_report_verifier: ExecutionReportVerifier | None = None,
                 max_fill_snapshot_age_seconds: int = 30, clock=time.time, timeout: float = 10.0):
        if not isinstance(database, (str, Path)):
            raise TypeError("统一账本database必须为str或Path")
        raw_database = str(database)
        if not raw_database or not raw_database.strip() or raw_database != raw_database.strip():
            raise ValueError("统一账本必须使用规范的持久化SQLite文件路径")
        if raw_database == ":memory:" or raw_database.startswith("file:"):
            raise ValueError("统一账本只接受持久化文件路径，禁止使用内存数据库或SQLite URI")
        self.database = str(Path(raw_database).expanduser().resolve())
        self.timeout = timeout
        self.risk_revaluation_service = risk_revaluation_service
        self.fill_snapshot_verifier = fill_snapshot_verifier
        self.execution_report_verifier = execution_report_verifier
        self.max_fill_snapshot_age_seconds = max_fill_snapshot_age_seconds
        self.clock = clock
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.budget = RiskBudgetLedger(self.database, timeout=timeout)
        self.orders = OrderLifecycleLedger(self.database, timeout=timeout)
        self.accounting = PersistentPaperAccountingLedger(self.database, timeout=timeout)
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS unified_fill_commits(
                fill_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
                result_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS reconciliation_locks(
                account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS risk_control_locks(
                account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS risk_control_events(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                event_type TEXT NOT NULL, reason TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS risk_control_events_no_update BEFORE UPDATE ON risk_control_events BEGIN SELECT RAISE(ABORT,'risk control events are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS risk_control_events_no_delete BEFORE DELETE ON risk_control_events BEGIN SELECT RAISE(ABORT,'risk control events are immutable'); END""")
            db.execute("""CREATE TABLE IF NOT EXISTS fill_snapshot_nonces(
                account_id TEXT NOT NULL, nonce TEXT NOT NULL, content_sha256 TEXT NOT NULL,
                fill_id TEXT NOT NULL UNIQUE, source_id TEXT NOT NULL, observed_at REAL NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(account_id, nonce))""")
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_event_posts(
                event_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                source_namespace TEXT NOT NULL, source_event_id TEXT NOT NULL, source_sequence INTEGER,
                idempotency_key TEXT NOT NULL, canonical_payload_sha256 TEXT NOT NULL,
                ledger_event_id INTEGER NOT NULL UNIQUE, cash_before TEXT NOT NULL, cash_after TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_namespace,source_event_id), UNIQUE(account_id,source_namespace,source_sequence),
                UNIQUE(account_id,idempotency_key))""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS accounting_event_posts_no_update BEFORE UPDATE ON accounting_event_posts
                BEGIN SELECT RAISE(ABORT,'accounting event posts are immutable'); END""")
            post_columns = {row[1] for row in db.execute("PRAGMA table_info(accounting_event_posts)")}
            if "source_sequence" not in post_columns:
                db.execute("ALTER TABLE accounting_event_posts ADD COLUMN source_sequence INTEGER")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS accounting_event_posts_source_sequence
                ON accounting_event_posts(account_id,source_namespace,source_sequence)
                WHERE source_sequence IS NOT NULL""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS accounting_event_posts_no_delete BEFORE DELETE ON accounting_event_posts
                BEGIN SELECT RAISE(ABORT,'accounting event posts are immutable'); END""")
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_approval_nonces(
                nonce TEXT PRIMARY KEY, event_id TEXT NOT NULL, account_id TEXT NOT NULL,
                approver_id TEXT NOT NULL, request_sha256 TEXT NOT NULL,
                approved_at TEXT, expires_at TEXT, signature BLOB,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(event_id) REFERENCES accounting_event_posts(event_id))""")
            nonce_columns = {row[1] for row in db.execute("PRAGMA table_info(accounting_approval_nonces)")}
            for column, declaration in (("approved_at","TEXT"),("expires_at","TEXT"),("signature","BLOB")):
                if column not in nonce_columns:
                    db.execute(f"ALTER TABLE accounting_approval_nonces ADD COLUMN {column} {declaration}")
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_event_source_evidence(
                event_id TEXT PRIMARY KEY, source_payload BLOB NOT NULL,
                source_payload_sha256 TEXT NOT NULL, signer_key_id TEXT NOT NULL,
                signature BLOB NOT NULL, canonical_payload_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(event_id) REFERENCES accounting_event_posts(event_id))""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS accounting_event_source_evidence_no_update
                BEFORE UPDATE ON accounting_event_source_evidence
                BEGIN SELECT RAISE(ABORT,'accounting source evidence is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS accounting_event_source_evidence_no_delete
                BEFORE DELETE ON accounting_event_source_evidence
                BEGIN SELECT RAISE(ABORT,'accounting source evidence is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS accounting_approval_nonces_no_update BEFORE UPDATE ON accounting_approval_nonces
                BEGIN SELECT RAISE(ABORT,'accounting approval nonces are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS accounting_approval_nonces_no_delete BEFORE DELETE ON accounting_approval_nonces
                BEGIN SELECT RAISE(ABORT,'accounting approval nonces are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS fill_snapshot_nonces_no_update BEFORE UPDATE ON fill_snapshot_nonces BEGIN SELECT RAISE(ABORT,'fill snapshot evidence is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS fill_snapshot_nonces_no_delete BEFORE DELETE ON fill_snapshot_nonces BEGIN SELECT RAISE(ABORT,'fill snapshot evidence is immutable'); END""")
            db.execute("""CREATE TABLE IF NOT EXISTS fill_portfolio_risk_evidence(
                fill_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, order_id TEXT NOT NULL,
                snapshot_sha256 TEXT NOT NULL, portfolio_risk_sha256 TEXT NOT NULL,
                portfolio_risk_valid INTEGER NOT NULL CHECK(portfolio_risk_valid IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(fill_id) REFERENCES unified_fill_commits(fill_id))""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS fill_portfolio_risk_evidence_no_update BEFORE UPDATE ON fill_portfolio_risk_evidence BEGIN SELECT RAISE(ABORT,'fill portfolio risk evidence is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS fill_portfolio_risk_evidence_no_delete BEFORE DELETE ON fill_portfolio_risk_evidence BEGIN SELECT RAISE(ABORT,'fill portfolio risk evidence is immutable'); END""")
            db.execute("""CREATE TABLE IF NOT EXISTS internal_audit_runs(
                audit_id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                status TEXT NOT NULL, differences TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS execution_report_evidence(
                fill_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, order_id TEXT NOT NULL,
                source_id TEXT NOT NULL, broker_execution_id TEXT NOT NULL,
                source_sequence INTEGER NOT NULL CHECK(source_sequence > 0),
                cumulative_filled_quantity INTEGER NOT NULL CHECK(cumulative_filled_quantity > 0),
                report_sha256 TEXT NOT NULL, nonce TEXT NOT NULL, executed_at TEXT NOT NULL,
                signed_envelope BLOB, broker_envelope_sha256 TEXT,
                broker_key_id TEXT, trust_registry_version INTEGER, broker_verified_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(account_id,source_id,broker_execution_id),
                UNIQUE(account_id,source_id,source_sequence),
                UNIQUE(account_id,source_id,nonce),
                FOREIGN KEY(fill_id) REFERENCES unified_fill_commits(fill_id))""")
            # Existing PAPER databases are migrated additively; old fixture rows remain NULL.
            evidence_columns = {row[1] for row in db.execute("PRAGMA table_info(execution_report_evidence)")}
            if "signed_envelope" not in evidence_columns:
                db.execute("ALTER TABLE execution_report_evidence ADD COLUMN signed_envelope BLOB")
            if "broker_envelope_sha256" not in evidence_columns:
                db.execute("ALTER TABLE execution_report_evidence ADD COLUMN broker_envelope_sha256 TEXT")
            if "broker_key_id" not in evidence_columns:
                db.execute("ALTER TABLE execution_report_evidence ADD COLUMN broker_key_id TEXT")
            if "trust_registry_version" not in evidence_columns:
                db.execute("ALTER TABLE execution_report_evidence ADD COLUMN trust_registry_version INTEGER")
            if "broker_verified_at" not in evidence_columns:
                db.execute("ALTER TABLE execution_report_evidence ADD COLUMN broker_verified_at TEXT")
            db.execute("""CREATE TRIGGER IF NOT EXISTS execution_report_evidence_no_update BEFORE UPDATE ON execution_report_evidence BEGIN SELECT RAISE(ABORT,'execution report evidence is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS execution_report_evidence_no_delete BEFORE DELETE ON execution_report_evidence BEGIN SELECT RAISE(ABORT,'execution report evidence is immutable'); END""")
            db.execute("""CREATE TABLE IF NOT EXISTS execution_report_quarantine(
                quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT, fill_id TEXT NOT NULL,
                account_id TEXT NOT NULL, order_id TEXT NOT NULL, source_id TEXT NOT NULL,
                broker_execution_id TEXT NOT NULL, source_sequence INTEGER NOT NULL,
                cumulative_filled_quantity INTEGER NOT NULL, report_sha256 TEXT NOT NULL,
                reason TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            quarantine_columns = {row[1] for row in db.execute("PRAGMA table_info(execution_report_quarantine)")}
            for column, declaration in (
                ("evidence_payload", "BLOB"),
                ("evidence_payload_sha256", "TEXT"),
                ("signed_envelope", "BLOB"),
                ("signed_envelope_sha256", "TEXT"),
            ):
                if column not in quarantine_columns:
                    db.execute(f"ALTER TABLE execution_report_quarantine ADD COLUMN {column} {declaration}")
            db.execute("""CREATE TRIGGER IF NOT EXISTS execution_report_quarantine_no_update BEFORE UPDATE ON execution_report_quarantine BEGIN SELECT RAISE(ABORT,'execution report quarantine is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS execution_report_quarantine_no_delete BEFORE DELETE ON execution_report_quarantine BEGIN SELECT RAISE(ABORT,'execution report quarantine is immutable'); END""")
            # Append-only receipt contract for a future recovery coordinator.
            # A receipt is not sufficient to clear quarantine: the account audit
            # continues to treat every quarantine row as unresolved until a
            # separately reviewed coordinator and independent audit are shipped.
            db.execute("""CREATE TABLE IF NOT EXISTS execution_report_quarantine_resolutions(
                resolution_id TEXT PRIMARY KEY,
                quarantine_id INTEGER NOT NULL UNIQUE,
                fill_id TEXT NOT NULL UNIQUE,
                account_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                report_sha256 TEXT NOT NULL CHECK(length(report_sha256)=64 AND report_sha256 NOT GLOB '*[^0-9a-f]*'),
                authorization_digest TEXT NOT NULL CHECK(length(authorization_digest)=64 AND authorization_digest NOT GLOB '*[^0-9a-f]*'),
                broker_evidence_digest TEXT NOT NULL CHECK(length(broker_evidence_digest)=64 AND broker_evidence_digest NOT GLOB '*[^0-9a-f]*'),
                approval_receipt_digest TEXT NOT NULL CHECK(length(approval_receipt_digest)=64 AND approval_receipt_digest NOT GLOB '*[^0-9a-f]*'),
                ledger_fingerprint TEXT NOT NULL CHECK(length(ledger_fingerprint)=64 AND ledger_fingerprint NOT GLOB '*[^0-9a-f]*'),
                resolution_type TEXT NOT NULL CHECK(resolution_type='RECOVERED_FILL'),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(quarantine_id) REFERENCES execution_report_quarantine(quarantine_id),
                FOREIGN KEY(fill_id) REFERENCES unified_fill_commits(fill_id)
            )""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS execution_report_quarantine_resolutions_no_update
                BEFORE UPDATE ON execution_report_quarantine_resolutions
                BEGIN SELECT RAISE(ABORT,'quarantine resolution receipts are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS execution_report_quarantine_resolutions_no_delete
                BEFORE DELETE ON execution_report_quarantine_resolutions
                BEGIN SELECT RAISE(ABORT,'quarantine resolution receipts are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS unified_fill_commits_no_update BEFORE UPDATE ON unified_fill_commits BEGIN SELECT RAISE(ABORT,'unified commits are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS unified_fill_commits_no_delete BEFORE DELETE ON unified_fill_commits BEGIN SELECT RAISE(ABORT,'unified commits are immutable'); END""")
            db.execute("COMMIT")

    @contextmanager
    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        try:
            yield db
        finally:
            db.close()

    def post_accounting_event(self, event: AccountingEventEnvelope, *, initiator_id: str,
                              approvals: tuple, approval_verifier, source_verifier,
                              trusted_source_key_ids: frozenset[str]) -> dict:
        """Atomically post a verified PAPER cash event and consume durable approval nonces."""
        if not isinstance(event, AccountingEventEnvelope):
            raise TypeError("event必须为AccountingEventEnvelope")
        if event.event_type not in {
            "CASH_DEPOSIT", "CASH_WITHDRAWAL", "CASH_DIVIDEND",
            "SPLIT", "REVERSE_SPLIT", "BONUS_SHARES",
        }:
            raise PermissionError("该公司行动类型尚无完整FIFO原子过账实现")
        if event.currency != "CNY":
            raise ValueError("A股PAPER账务事件当前仅接受CNY")
        if not verify_source_evidence(event, verifier=source_verifier, trusted_signer_key_ids=trusted_source_key_ids):
            raise PermissionError("来源签名或可信来源密钥验证失败")
        now = datetime.now(timezone.utc)
        if event.created_at > now or event.effective_at > now:
            raise ValueError("账务事件时间不得晚于当前时间")
        if not isinstance(approvals, tuple) or len(approvals) != 2:
            raise PermissionError("必须提供两份独立审批")
        if any(item.expires_at - item.approved_at > timedelta(minutes=15)
               for item in approvals):
            raise PermissionError("审批有效期不得超过15分钟")
        request_digest = event.canonical_payload_sha256
        if not verify_dual_approval(request_sha256=request_digest, initiator_id=initiator_id,
                                    approvals=approvals, now=now,
                                    verifier=approval_verifier):
            raise PermissionError("双人审批验证失败或已过期")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT event_id,canonical_payload_sha256,ledger_event_id,cash_after "
                               "FROM accounting_event_posts WHERE source_namespace=? AND source_event_id=?",
                               (event.source_namespace,event.source_event_id)).fetchone()
            if prior is not None:
                if prior["canonical_payload_sha256"] != request_digest:
                    raise ValueError("同一来源事件身份对应不同内容，拒绝幂等冲突")
                db.commit()
                return {"status":"IDEMPOTENT_REPLAY","event_id":prior["event_id"],
                        "ledger_event_id":prior["ledger_event_id"],"cash_after":Decimal(prior["cash_after"])}
            if db.execute("SELECT 1 FROM accounting_event_posts WHERE event_id=? OR (account_id=? AND idempotency_key=?)",
                          (event.event_id,event.account_id,event.idempotency_key)).fetchone():
                raise ValueError("账务事件ID或来源幂等身份已被其他事件占用")
            if event.source_sequence is not None:
                previous_sequence = db.execute(
                    "SELECT MAX(source_sequence) FROM accounting_event_posts "
                    "WHERE account_id=? AND source_namespace=?",
                    (event.account_id,event.source_namespace),
                ).fetchone()[0]
                if previous_sequence is not None and event.source_sequence <= previous_sequence:
                    raise ValueError("来源事件序号必须严格递增，拒绝重复或乱序事件")
            for approval in approvals:
                if db.execute("SELECT 1 FROM accounting_approval_nonces WHERE nonce=?",(approval.nonce,)).fetchone():
                    raise ValueError("双人审批nonce已被消费，拒绝重放")
            account = db.execute("SELECT cash FROM accounting_accounts WHERE account_id=?",(event.account_id,)).fetchone()
            if account is None:
                raise KeyError("会计账户不存在")
            for table in ("reconciliation_locks","risk_control_locks"):
                lock = db.execute(f"SELECT locked FROM {table} WHERE account_id=?",(event.account_id,)).fetchone()
                if lock is not None and lock["locked"] == 1:
                    raise PermissionError("账户已锁定，禁止账务事件入账")
            cash_before = Decimal(account["cash"])
            if not cash_before.is_finite() or cash_before < 0:
                raise ValueError("账户现金余额不可用")
            if event.event_type == "CASH_DIVIDEND":
                held = db.execute("SELECT COALESCE(SUM(quantity),0) FROM accounting_lots WHERE account_id=? AND instrument=?",
                                  (event.account_id,event.instrument)).fetchone()[0]
                if held != event.terms["eligible_quantity"]:
                    raise ValueError("分红合资格数量与账本当前持仓不一致")
            if event.event_type in {"SPLIT", "REVERSE_SPLIT", "BONUS_SHARES"}:
                numerator = int(event.terms["numerator"])
                denominator = int(event.terms["denominator"])
                lots = db.execute(
                    "SELECT lot_id,quantity,unit_cost FROM accounting_lots WHERE account_id=? AND instrument=?",
                    (event.account_id, event.instrument),
                ).fetchall()
                if not lots:
                    raise ValueError("股份公司行动缺少可调整持仓批次")
                for lot in lots:
                    scaled = lot["quantity"] * numerator
                    if scaled % denominator:
                        raise ValueError("公司行动产生碎股，缺少经验证的现金结算规则")
                    new_quantity = scaled // denominator
                    if new_quantity <= 0:
                        raise ValueError("公司行动后的持仓数量无效")
                    new_cost = (Decimal(lot["unit_cost"]) * Decimal(denominator) / Decimal(numerator))
                    db.execute(
                        "UPDATE accounting_lots SET quantity=?, unit_cost=? WHERE lot_id=?",
                        (new_quantity, str(new_cost), lot["lot_id"]),
                    )
            cash_after = cash_before + event.cash_delta
            if not cash_after.is_finite() or cash_after < 0:
                raise ValueError("账务事件将导致可用现金为负，拒绝入账")
            if event.event_type == "CASH_WITHDRAWAL":
                unresolved_buy = db.execute(
                    """SELECT order_id FROM lifecycle_orders
                       WHERE account_id=? AND side='BUY'
                         AND (status='UNKNOWN'
                              OR (status IN ('CREATED','ACKNOWLEDGED','PARTIALLY_FILLED','CANCEL_PENDING')
                                  AND quantity > filled_quantity))
                       ORDER BY order_id LIMIT 1""",
                    (event.account_id,),
                ).fetchone()
                if unresolved_buy is not None:
                    raise PermissionError(
                        "存在未终结或状态未知的买入订单；可用现金/订单冻结资金尚未统一核算，拒绝出金"
                    )
            payload = {"event_id":event.event_id,"account_id":event.account_id,"event_type":event.event_type,
                "source_namespace":event.source_namespace,"source_event_id":event.source_event_id,
                "idempotency_key":event.idempotency_key,"canonical_payload_sha256":request_digest,
                "source_payload_sha256":event.source_payload_sha256,"source_signer_key_id":event.source_signer_key_id,
                "source_sequence":event.source_sequence,"currency":event.currency,
                "effective_at":event.effective_at.astimezone(timezone.utc).isoformat(),
                "created_at":event.created_at.astimezone(timezone.utc).isoformat(),
                "cash_delta":str(event.cash_delta),"cash_before":str(cash_before),"cash_after":str(cash_after),
                "instrument":event.instrument,"quantity_delta":event.quantity_delta,
                "terms":json.loads(event._terms_json),"request_sha256":request_digest,
                "initiator_id":initiator_id,"approver_ids":[item.approver_id for item in approvals],
                "approval_nonces":[item.nonce for item in approvals]}
            cursor = db.execute("INSERT INTO accounting_events(account_id,fill_id,event_type,payload) VALUES(?,NULL,'PAPER_ACCOUNTING_EVENT_POSTED',?)",
                                (event.account_id,json.dumps(payload,sort_keys=True,separators=(",",":"))))
            ledger_event_id = cursor.lastrowid
            db.execute("UPDATE accounting_accounts SET cash=? WHERE account_id=?",(str(cash_after),event.account_id))
            db.execute("INSERT INTO accounting_event_posts(event_id,account_id,source_namespace,source_event_id,source_sequence,idempotency_key,canonical_payload_sha256,ledger_event_id,cash_before,cash_after) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (event.event_id,event.account_id,event.source_namespace,event.source_event_id,event.source_sequence,event.idempotency_key,request_digest,ledger_event_id,str(cash_before),str(cash_after)))
            db.execute(
                "INSERT INTO accounting_event_source_evidence(event_id,source_payload,source_payload_sha256,"
                "signer_key_id,signature,canonical_payload_sha256) VALUES(?,?,?,?,?,?)",
                (event.event_id,event.source_payload,event.source_payload_sha256,
                 event.source_signer_key_id,event.source_signature,request_digest),
            )
            for approval in approvals:
                db.execute(
                    "INSERT INTO accounting_approval_nonces(nonce,event_id,account_id,approver_id,"
                    "request_sha256,approved_at,expires_at,signature) VALUES(?,?,?,?,?,?,?,?)",
                    (approval.nonce,event.event_id,event.account_id,approval.approver_id,
                     request_digest,approval.approved_at.astimezone(timezone.utc).isoformat(),
                     approval.expires_at.astimezone(timezone.utc).isoformat(),approval.signature),
                )
            db.commit()
            return {"status":"POSTED","event_id":event.event_id,"ledger_event_id":ledger_event_id,
                    "cash_before":cash_before,"cash_after":cash_after}
    def audit_account(self, account_id: str) -> dict:
        """Cross-check order, fill, budget and accounting books; lock on any mismatch.

        This is an internal paper-ledger invariant audit, not independent broker
        reconciliation. It deliberately fails closed when required books are absent.
        """
        if not isinstance(account_id, str) or not account_id.strip() or len(account_id) > 128:
            raise ValueError("account_id无效")
        account_id = account_id.strip()
        differences: list[str] = []
        counts: dict[str, int] = {}
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            exists = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"budget_limits", "reservations", "fills", "lifecycle_orders", "lifecycle_fills",
                        "accounting_accounts", "accounting_lots", "accounting_fills", "unified_fill_commits",
                        "fill_portfolio_risk_evidence", "execution_report_evidence", "execution_report_quarantine",
                        "execution_report_quarantine_resolutions", "accounting_event_posts",
                        "accounting_approval_nonces", "accounting_event_source_evidence", "lifecycle_authoritative_reports", "lifecycle_events"}
            missing = sorted(required - exists)
            if missing:
                differences.append("缺少账本表:" + ",".join(missing))
            if not missing:
                acct = db.execute("SELECT * FROM accounting_accounts WHERE account_id=?", (account_id,)).fetchone()
                if acct is None:
                    differences.append("缺少会计账户")
                else:
                    try:
                        cash = Decimal(acct["cash"])
                        if not cash.is_finite() or cash < 0:
                            differences.append("现金余额为负或非有限数")
                    except Exception:
                        differences.append("现金余额不可解析")
                orders = db.execute("SELECT * FROM lifecycle_orders WHERE account_id=?", (account_id,)).fetchall()
                reservations = db.execute("SELECT * FROM reservations WHERE account_id=?", (account_id,)).fetchall()
                fills = db.execute("SELECT lf.fill_id,lf.order_id,lf.quantity,lf.risk_amount,lo.instrument,lo.side,lo.reservation_id FROM lifecycle_fills lf JOIN lifecycle_orders lo ON lo.order_id=lf.order_id WHERE lo.account_id=? ORDER BY lf.fill_id", (account_id,)).fetchall()
                budget_fills = db.execute("SELECT f.fill_id,f.risk_amount,f.reservation_id,r.account_id FROM fills f JOIN reservations r ON r.reservation_id=f.reservation_id WHERE r.account_id=? ORDER BY f.fill_id", (account_id,)).fetchall()
                accounting_fills = db.execute("SELECT fill_id,quantity,instrument,side,price,fees,executed_at,realized_pnl FROM accounting_fills WHERE account_id=? ORDER BY fill_id", (account_id,)).fetchall()
                try:
                    if acct is not None:
                        recorded_realized = Decimal(acct["realized_pnl"])
                        fill_realized = [Decimal(row["realized_pnl"]) for row in accounting_fills]
                        if (not recorded_realized.is_finite()
                                or not all(value.is_finite() for value in fill_realized)
                                or sum(fill_realized, Decimal("0")) != recorded_realized):
                            differences.append("会计账户已实现盈亏与全部成交明细汇总不一致")
                except Exception:
                    differences.append("会计账户或成交明细已实现盈亏不可解析")
                commit_rows = db.execute("SELECT fill_id,order_id,result_json FROM unified_fill_commits WHERE order_id IN (SELECT order_id FROM lifecycle_orders WHERE account_id=?) ORDER BY fill_id", (account_id,)).fetchall()
                # The append-only accounting event stream must contain exactly
                # one posting event for every immutable unified-fill receipt.
                posting_events = db.execute(
                    "SELECT event_id,fill_id,payload FROM accounting_events "
                    "WHERE account_id=? AND event_type='UNIFIED_FILL_POSTED' ORDER BY event_id",
                    (account_id,),
                ).fetchall()
                posting_event_map = {}
                for event in posting_events:
                    if event["fill_id"] in posting_event_map:
                        differences.append(
                            f"同一成交存在重复的不可变会计入账事件:{event['fill_id']}"
                        )
                    else:
                        posting_event_map[event["fill_id"]] = event
                commit_ids = {row["fill_id"] for row in commit_rows}
                if set(posting_event_map) != commit_ids:
                    differences.append("不可变会计入账事件与统一成交回执缺失或多记")
                for commit_row in commit_rows:
                    event = posting_event_map.get(commit_row["fill_id"])
                    if event is None:
                        continue
                    try:
                        receipt = json.loads(commit_row["result_json"])
                        event_payload = json.loads(event["payload"])
                        bound_fields = (
                            "quantity", "price", "fees", "executed_at", "risk_amount",
                            "cash_after", "realized_pnl", "fill_snapshot_sha256",
                            "fill_snapshot_nonce", "portfolio_risk_sha256",
                            "risk_revaluation_digest", "risk_policy_id", "risk_policy_version",
                            "execution_report_sha256", "execution_source_id",
                            "broker_execution_id", "execution_source_sequence",
                        )
                        if (event_payload.get("fill_id") != commit_row["fill_id"]
                                or event_payload.get("order_id") != commit_row["order_id"]
                                or any(key in receipt and event_payload.get(key) != receipt.get(key) for key in bound_fields)):
                            differences.append(
                                f"不可变会计入账事件与统一成交回执字段不一致:{commit_row['fill_id']}"
                            )
                    except Exception:
                        differences.append(
                            f"不可变会计入账事件载荷不可解析:{commit_row['fill_id']}"
                        )
                # Cross-check cash-event receipts and the durable two-person nonce journal.
                cash_posts = db.execute(
                    "SELECT * FROM accounting_event_posts WHERE account_id=? ORDER BY ledger_event_id",
                    (account_id,),
                ).fetchall()
                cash_post_events = db.execute(
                    "SELECT event_id,payload FROM accounting_events WHERE account_id=? "
                    "AND event_type='PAPER_ACCOUNTING_EVENT_POSTED' ORDER BY event_id",
                    (account_id,),
                ).fetchall()
                if len(cash_posts) != len(cash_post_events):
                    differences.append("资金事件回执与不可变会计事件数量不一致")
                post_by_ledger = {row["ledger_event_id"]: row for row in cash_posts}
                for cash_event in cash_post_events:
                    try:
                        payload = json.loads(cash_event["payload"])
                        post = post_by_ledger.get(cash_event["event_id"])
                        if (post is None or post["event_id"] != payload["event_id"]
                                or payload.get("account_id") != account_id
                                or post["source_sequence"] != payload.get("source_sequence")
                                or post["canonical_payload_sha256"] != payload["canonical_payload_sha256"]
                                or post["idempotency_key"] != payload["idempotency_key"]
                                or post["cash_before"] != payload["cash_before"]
                                or post["cash_after"] != payload["cash_after"]):
                            differences.append(f"资金事件回执绑定不一致:{payload.get('event_id')}")
                        source_evidence = db.execute(
                            "SELECT * FROM accounting_event_source_evidence WHERE event_id=?",
                            (payload["event_id"],),
                        ).fetchone()
                        if (source_evidence is None
                                or sha256(source_evidence["source_payload"]).hexdigest() != payload["source_payload_sha256"]
                                or source_evidence["source_payload_sha256"] != payload["source_payload_sha256"]
                                or source_evidence["signer_key_id"] != payload["source_signer_key_id"]
                                or source_evidence["canonical_payload_sha256"] != payload["canonical_payload_sha256"]
                                or not isinstance(source_evidence["signature"], bytes)
                                or not source_evidence["signature"]):
                            differences.append(f"资金事件来源证据绑定不一致:{payload.get('event_id')}")
                        nonce_rows = db.execute(
                            "SELECT nonce,account_id,approver_id,request_sha256,approved_at,expires_at,signature "
                            "FROM accounting_approval_nonces WHERE event_id=? ORDER BY approver_id",
                            (payload["event_id"],),
                        ).fetchall()
                        approval_times_valid = True
                        for approval_row in nonce_rows:
                            try:
                                approved_at = datetime.fromisoformat(approval_row["approved_at"])
                                expires_at = datetime.fromisoformat(approval_row["expires_at"])
                                if (approved_at.tzinfo is None or approved_at.utcoffset() is None
                                        or expires_at.tzinfo is None or expires_at.utcoffset() is None
                                        or expires_at <= approved_at
                                        or expires_at - approved_at > timedelta(minutes=15)):
                                    approval_times_valid = False
                            except (TypeError, ValueError):
                                approval_times_valid = False
                        initiator_id = payload.get("initiator_id")
                        approver_ids = payload.get("approver_ids", [])
                        approval_nonces = payload.get("approval_nonces", [])
                        if (len(nonce_rows) != 2
                                or {row["nonce"] for row in nonce_rows} != set(approval_nonces)
                                or {row["approver_id"] for row in nonce_rows} != set(approver_ids)
                                or any(row["account_id"] != account_id
                                       or row["request_sha256"] != payload["request_sha256"]
                                       or not row["approved_at"] or not row["expires_at"]
                                       or not isinstance(row["signature"], bytes) or not row["signature"]
                                       for row in nonce_rows)
                                or not approval_times_valid
                                or len(set(approver_ids)) != 2
                                or len(set(approval_nonces)) != 2
                                or (initiator_id is not None and initiator_id in set(approver_ids))
                                or payload["request_sha256"] != payload["canonical_payload_sha256"]):
                            differences.append(f"资金事件双人审批nonce账本不一致:{payload.get('event_id')}")
                    except Exception:
                        differences.append("资金事件或双人审批nonce证据不可解析")
                # Rebuild cash and net quantities from immutable unified-fill
                # receipts rather than trusting mutable accounting aggregates/lots.
                try:
                    if acct is not None:
                        opening_rows = db.execute(
                            "SELECT payload FROM accounting_events WHERE account_id=? AND event_type='ACCOUNT_OPENED' ORDER BY event_id",
                            (account_id,),
                        ).fetchall()
                        if len(opening_rows) != 1:
                            raise ValueError("missing or duplicate account-open event")
                        opening_payload = json.loads(opening_rows[0]["payload"])
                        expected_cash = Decimal(opening_payload["initial_cash"])
                        recorded_initial_cash = Decimal(acct["initial_cash"])
                        if (not expected_cash.is_finite() or expected_cash <= 0
                                or not recorded_initial_cash.is_finite()
                                or expected_cash != recorded_initial_cash):
                            raise ValueError("account initial cash does not match immutable opening event")
                        order_map = {row["order_id"]: row for row in orders}
                        # Verify the append-only event stream as a sequential cash
                        # ledger, not merely as isolated receipt snapshots.
                        running_event_cash = expected_cash
                        commit_by_fill = {row["fill_id"]: row for row in commit_rows}
                        cash_stream_events = db.execute(
                            "SELECT event_id,fill_id,event_type,payload FROM accounting_events "
                            "WHERE account_id=? AND event_type IN "
                            "('UNIFIED_FILL_POSTED','PAPER_ACCOUNTING_EVENT_POSTED') ORDER BY event_id",
                            (account_id,),
                        ).fetchall()
                        for event_row in cash_stream_events:
                            try:
                                event_payload = json.loads(event_row["payload"])
                                if event_row["event_type"] == "PAPER_ACCOUNTING_EVENT_POSTED":
                                    delta = Decimal(event_payload["cash_delta"])
                                    cash_before = Decimal(event_payload["cash_before"])
                                    cash_after = Decimal(event_payload["cash_after"])
                                    if (not delta.is_finite() or not cash_before.is_finite()
                                            or not cash_after.is_finite()
                                            or cash_before != running_event_cash
                                            or cash_after != running_event_cash + delta):
                                        differences.append(
                                            f"不可变资金事件现金流水衔接或金额计算不一致:{event_payload.get('event_id')}"
                                        )
                                    running_event_cash = cash_after
                                    continue
                                fill_id = event_row["fill_id"]
                                commit_row = commit_by_fill.get(fill_id)
                                if commit_row is None:
                                    continue
                                order_row = order_map.get(commit_row["order_id"])
                                if order_row is None:
                                    raise ValueError("missing event order")
                                quantity = event_payload.get("quantity")
                                if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                                    raise ValueError("invalid event quantity")
                                price = Decimal(event_payload["price"])
                                fees = Decimal(event_payload["fees"])
                                cash_before = Decimal(event_payload["cash_before"])
                                cash_after = Decimal(event_payload["cash_after"])
                                if (not price.is_finite() or price <= 0 or not fees.is_finite()
                                        or fees < 0 or not cash_before.is_finite()
                                        or not cash_after.is_finite()):
                                    raise ValueError("invalid event cash values")
                                if order_row["side"] == "BUY":
                                    calculated_after = running_event_cash - price * quantity - fees
                                elif order_row["side"] == "SELL":
                                    calculated_after = running_event_cash + price * quantity - fees
                                else:
                                    raise ValueError("invalid event order side")
                                if cash_before != running_event_cash or cash_after != calculated_after:
                                    differences.append(
                                        f"不可变会计事件现金流水前后衔接或金额计算不一致:{fill_id}"
                                    )
                                running_event_cash = cash_after
                            except Exception:
                                differences.append(
                                    f"不可变会计事件现金流水载荷不可解析:{event_row['fill_id']}"
                                )
                        expected_positions: dict[str, int] = {}
                        for commit_row in commit_rows:
                            payload = json.loads(commit_row["result_json"])
                            order_row = order_map.get(commit_row["order_id"])
                            if order_row is None:
                                raise ValueError("missing order")
                            qty = payload.get("quantity")
                            if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
                                raise ValueError("invalid receipt quantity")
                            price = Decimal(payload["price"])
                            fees = Decimal(payload["fees"])
                            if not price.is_finite() or price <= 0 or not fees.is_finite() or fees < 0:
                                raise ValueError("invalid receipt monetary values")
                            gross = price * qty
                            symbol = order_row["instrument"]
                            if order_row["side"] == "BUY":
                                expected_cash -= gross + fees
                                expected_positions[symbol] = expected_positions.get(symbol, 0) + qty
                            elif order_row["side"] == "SELL":
                                expected_cash += gross - fees
                                expected_positions[symbol] = expected_positions.get(symbol, 0) - qty
                                if expected_positions[symbol] < 0:
                                    raise ValueError("negative reconstructed position")
                            else:
                                raise ValueError("invalid order side")
                        share_events = db.execute(
                            "SELECT payload FROM accounting_events WHERE account_id=? "
                            "AND event_type='PAPER_ACCOUNTING_EVENT_POSTED' ORDER BY event_id",
                            (account_id,),
                        ).fetchall()
                        for share_event_row in share_events:
                            payload = json.loads(share_event_row["payload"])
                            if payload.get("event_type") not in {"SPLIT", "REVERSE_SPLIT", "BONUS_SHARES"}:
                                continue
                            symbol = payload.get("instrument")
                            terms = payload.get("terms") or {}
                            numerator = int(terms["numerator"])
                            denominator = int(terms["denominator"])
                            current = expected_positions.get(symbol, 0)
                            scaled = current * numerator
                            if scaled % denominator:
                                raise ValueError("share action reconstruction produced fractional shares")
                            expected_positions[symbol] = scaled // denominator
                        expected_positions = {symbol: qty for symbol, qty in expected_positions.items() if qty}
                        cash_event_rows = db.execute(
                            "SELECT payload FROM accounting_events WHERE account_id=? "
                            "AND event_type='PAPER_ACCOUNTING_EVENT_POSTED' ORDER BY event_id",
                            (account_id,),
                        ).fetchall()
                        for cash_event_row in cash_event_rows:
                            expected_cash += Decimal(json.loads(cash_event_row["payload"])["cash_delta"])
                        recorded_cash = Decimal(acct["cash"])
                        if (not recorded_cash.is_finite() or expected_cash != recorded_cash
                                or running_event_cash != recorded_cash):
                            differences.append("会计账户现金余额与不可变事件流水/成交回执重建结果不一致")
                        lot_rows = db.execute(
                            "SELECT lot_id,source_fill_id,instrument,quantity,unit_cost,bought_on "
                            "FROM accounting_lots WHERE account_id=?",
                            (account_id,),
                        ).fetchall()
                        receipt_by_fill = {row["fill_id"]: row for row in commit_rows}
                        lot_positions: dict[str, int] = {}
                        for lot_row in lot_rows:
                            if isinstance(lot_row["quantity"], bool) or not isinstance(lot_row["quantity"], int):
                                raise ValueError("invalid lot quantity")
                            source_commit = receipt_by_fill.get(lot_row["source_fill_id"])
                            source_order = order_map.get(source_commit["order_id"]) if source_commit is not None else None
                            if source_commit is None or source_order is None or source_order["side"] != "BUY":
                                differences.append(
                                    f"FIFO持仓批次缺少有效的不可变买入来源:{lot_row['lot_id']}"
                                )
                            else:
                                source_payload = json.loads(source_commit["result_json"])
                                source_quantity = source_payload["quantity"]
                                expected_lot_id = sha256(
                                    f"{account_id}|{lot_row['source_fill_id']}".encode()
                                ).hexdigest()
                                expected_unit_cost = (
                                    Decimal(source_payload["price"]) * source_quantity
                                    + Decimal(source_payload["fees"])
                                ) / source_quantity
                                expected_bought_on = datetime.fromisoformat(
                                    source_payload["executed_at"]
                                ).date().isoformat()
                                share_events = db.execute(
                                    "SELECT payload FROM accounting_events WHERE account_id=? "
                                    "AND event_type='PAPER_ACCOUNTING_EVENT_POSTED' ORDER BY event_id",
                                    (account_id,),
                                ).fetchall()
                                adjusted_quantity = source_quantity
                                adjusted_cost = expected_unit_cost
                                for share_event_row in share_events:
                                    payload = json.loads(share_event_row["payload"])
                                    if (payload.get("event_type") not in {"SPLIT", "REVERSE_SPLIT", "BONUS_SHARES"}
                                            or payload.get("instrument") != lot_row["instrument"]):
                                        continue
                                    terms = payload.get("terms") or {}
                                    numerator = int(terms["numerator"])
                                    denominator = int(terms["denominator"])
                                    scaled = adjusted_quantity * numerator
                                    if scaled % denominator:
                                        raise ValueError("lot share-action replay produced fractional shares")
                                    adjusted_quantity = scaled // denominator
                                    adjusted_cost = adjusted_cost * Decimal(denominator) / Decimal(numerator)
                                if (lot_row["lot_id"] != expected_lot_id
                                        or lot_row["instrument"] != source_order["instrument"]
                                        or lot_row["bought_on"] != expected_bought_on
                                        or Decimal(lot_row["unit_cost"]) != adjusted_cost
                                        or lot_row["quantity"] > adjusted_quantity):
                                    differences.append(
                                        f"FIFO批次成本/身份与不可变买入回执不一致:{lot_row['lot_id']}"
                                    )
                            lot_positions[lot_row["instrument"]] = (
                                lot_positions.get(lot_row["instrument"], 0) + lot_row["quantity"]
                            )
                        lot_positions = {symbol: qty for symbol, qty in lot_positions.items() if qty}
                        if lot_positions != expected_positions:
                            differences.append("FIFO持仓批次数量与不可变成交回执重建的净持仓不一致")
                except Exception:
                    differences.append("现金或持仓无法依据不可变成交回执完整重建")
                portfolio_rows = db.execute("SELECT fill_id,snapshot_sha256,portfolio_risk_sha256,portfolio_risk_valid FROM fill_portfolio_risk_evidence WHERE account_id=? ORDER BY fill_id", (account_id,)).fetchall()
                execution_rows = db.execute("SELECT fill_id,account_id,order_id,source_id,broker_execution_id,source_sequence,cumulative_filled_quantity,report_sha256,nonce,executed_at,signed_envelope,broker_envelope_sha256,broker_key_id,trust_registry_version,broker_verified_at FROM execution_report_evidence WHERE account_id=? ORDER BY fill_id", (account_id,)).fetchall()
                terminal_rows = db.execute("""SELECT report_id,order_id,account_id,source_id,source_sequence,status,
                    cumulative_filled_quantity,payload_sha256,nonce,signed_envelope,envelope_sha256,
                    broker_key_id,trust_registry_version,broker_verified_at
                    FROM lifecycle_authoritative_reports WHERE account_id=? ORDER BY report_id""",
                    (account_id,)).fetchall()
                terminal_events = db.execute("""SELECT order_id,event_key,payload FROM lifecycle_events
                    WHERE account_id=? AND event_type='AUTHORITATIVE_TERMINAL_CONFIRMED' ORDER BY event_id""",
                    (account_id,)).fetchall()
                # Quarantine rows are immutable evidence. Until an independently
                # reviewed append-only resolution ledger exists, every row remains
                # unresolved and must keep the internal account audit from PASS.
                quarantined_rows = db.execute(
                    "SELECT quarantine_id,fill_id,order_id,report_sha256,evidence_payload,evidence_payload_sha256,signed_envelope,signed_envelope_sha256 FROM execution_report_quarantine "
                    "WHERE account_id=? ORDER BY quarantine_id", (account_id,)
                ).fetchall()
                counts = {"orders":len(orders),"reservations":len(reservations),"lifecycle_fills":len(fills),
                          "budget_fills":len(budget_fills),"accounting_fills":len(accounting_fills),
                          "unified_commits":len(commit_rows),"portfolio_risk_evidence":len(portfolio_rows),
                          "execution_report_evidence":len(execution_rows),
                          "unresolved_quarantine":len(quarantined_rows),
                          "terminal_report_evidence":len(terminal_rows)}
                if quarantined_rows:
                    differences.append(
                        f"存在未解决的隔离成交证据:{len(quarantined_rows)}条"
                    )
                    for quarantined in quarantined_rows:
                        evidence = quarantined["evidence_payload"]
                        evidence_digest = quarantined["evidence_payload_sha256"]
                        if (not isinstance(evidence, bytes) or not evidence
                                or not isinstance(evidence_digest, str)
                                or sha256(evidence).hexdigest() != evidence_digest
                                or evidence_digest != quarantined["report_sha256"]):
                            differences.append(
                                f"隔离成交原始规范化证据缺失或摘要不匹配:{quarantined['quarantine_id']}"
                            )
                        elif quarantined["signed_envelope"] is not None and (
                                not isinstance(quarantined["signed_envelope"], bytes)
                                or not quarantined["signed_envelope"]
                                or quarantined["signed_envelope_sha256"] != sha256(quarantined["signed_envelope"]).hexdigest()):
                            differences.append(
                                f"隔离成交券商签名信封缺失或摘要不匹配:{quarantined['quarantine_id']}"
                            )
                        elif quarantined["signed_envelope"] is None and quarantined["signed_envelope_sha256"] is not None:
                            differences.append(
                                f"隔离成交签名信封摘要无对应原始信封:{quarantined['quarantine_id']}"
                            )
                order_ids = {r["order_id"] for r in orders}
                for order in orders:
                    qty = db.execute("SELECT COALESCE(SUM(quantity),0) FROM lifecycle_fills WHERE order_id=?", (order["order_id"],)).fetchone()[0]
                    if qty != order["filled_quantity"]:
                        differences.append(f"订单累计成交数量不一致:{order['order_id']}")
                    if order["filled_quantity"] > order["quantity"]:
                        differences.append(f"订单成交数量超限:{order['order_id']}")
                lf_ids = {r["fill_id"] for r in fills}
                bf_ids = {r["fill_id"] for r in budget_fills}
                af_ids = {r["fill_id"] for r in accounting_fills}
                uc_ids = {r["fill_id"] for r in commit_rows}
                if not (lf_ids == bf_ids == af_ids == uc_ids):
                    differences.append("成交在订单/预算/会计/统一提交账本之间缺失或多记")
                portfolio_map = {r["fill_id"]: r for r in portfolio_rows}
                execution_map = {r["fill_id"]: r for r in execution_rows}
                if set(execution_map) != {r["fill_id"] for r in commit_rows}:
                    differences.append("成交执行报告证据与统一成交提交不一致")
                for commit in commit_rows:
                    evidence = execution_map.get(commit["fill_id"])
                    try:
                        commit_payload = json.loads(commit["result_json"])
                    except Exception:
                        commit_payload = {}
                    if (evidence is None or evidence["account_id"] != account_id
                            or evidence["order_id"] != commit["order_id"]
                            or evidence["source_id"] != commit_payload.get("execution_source_id")
                            or evidence["broker_execution_id"] != commit_payload.get("broker_execution_id")
                            or evidence["source_sequence"] != commit_payload.get("execution_source_sequence")
                            or evidence["cumulative_filled_quantity"] != commit_payload.get("cumulative_filled_quantity")
                            or len(evidence["report_sha256"]) != 64
                            or evidence["report_sha256"] != commit_payload.get("execution_report_sha256")):
                        differences.append(f"成交执行报告证据缺失或绑定不一致:{commit['fill_id']}")
                    elif evidence["signed_envelope"] is not None:
                        if (not isinstance(evidence["signed_envelope"], bytes)
                                or evidence["broker_envelope_sha256"] != sha256(evidence["signed_envelope"]).hexdigest()):
                            differences.append(f"原始券商签名信封完整性校验失败:{commit['fill_id']}")
                        try:
                            verified_at = datetime.fromisoformat(evidence["broker_verified_at"].replace("Z", "+00:00"))
                            receipt_valid = (
                                isinstance(evidence["broker_key_id"], str) and bool(evidence["broker_key_id"].strip())
                                and isinstance(evidence["trust_registry_version"], int)
                                and not isinstance(evidence["trust_registry_version"], bool)
                                and evidence["trust_registry_version"] > 0
                                and verified_at.tzinfo is not None and verified_at.utcoffset() is not None
                                and evidence["broker_verified_at"] == commit_payload.get("broker_verified_at")
                                and evidence["broker_key_id"] == commit_payload.get("broker_key_id")
                                and evidence["trust_registry_version"] == commit_payload.get("trust_registry_version")
                                and evidence["broker_envelope_sha256"] == commit_payload.get("broker_envelope_sha256")
                            )
                        except (AttributeError, TypeError, ValueError):
                            receipt_valid = False
                        if not receipt_valid:
                            differences.append(f"券商验签凭据缺失或绑定不一致:{commit['fill_id']}")
                    elif any(evidence[field] is not None for field in (
                            "broker_envelope_sha256", "broker_key_id",
                            "trust_registry_version", "broker_verified_at")):
                        differences.append(f"无原始信封却存在券商验签凭据:{commit['fill_id']}")
                terminal_event_map = {event["event_key"]: event for event in terminal_events}
                if len(terminal_event_map) != len(terminal_events) or set(terminal_event_map) != {
                        row["report_id"] for row in terminal_rows}:
                    differences.append("权威订单终态报告与不可变生命周期审计事件不一致")
                for report in terminal_rows:
                    event = terminal_event_map.get(report["report_id"])
                    try:
                        event_payload = json.loads(event["payload"]) if event is not None else {}
                    except Exception:
                        event_payload = {}
                    base_valid = (
                        event is not None and event["order_id"] == report["order_id"]
                        and event_payload.get("status") == report["status"]
                        and event_payload.get("source_id") == report["source_id"]
                        and event_payload.get("source_sequence") == report["source_sequence"]
                        and event_payload.get("cumulative_filled_quantity") == report["cumulative_filled_quantity"]
                        and event_payload.get("report_sha256") == report["payload_sha256"]
                    )
                    if report["signed_envelope"] is not None:
                        try:
                            verified_at = datetime.fromisoformat(report["broker_verified_at"].replace("Z", "+00:00"))
                            receipt_valid = (
                                isinstance(report["signed_envelope"], bytes)
                                and report["envelope_sha256"] == sha256(report["signed_envelope"]).hexdigest()
                                and isinstance(report["broker_key_id"], str)
                                and bool(report["broker_key_id"].strip())
                                and isinstance(report["trust_registry_version"], int)
                                and not isinstance(report["trust_registry_version"], bool)
                                and report["trust_registry_version"] > 0
                                and verified_at.tzinfo is not None and verified_at.utcoffset() is not None
                                and event_payload.get("envelope_sha256") == report["envelope_sha256"]
                                and event_payload.get("broker_key_id") == report["broker_key_id"]
                                and event_payload.get("trust_registry_version") == report["trust_registry_version"]
                                and event_payload.get("broker_verified_at") == report["broker_verified_at"]
                            )
                        except (AttributeError, TypeError, ValueError):
                            receipt_valid = False
                        if not base_valid or not receipt_valid:
                            differences.append(f"权威订单终态券商验签凭据缺失或绑定不一致:{report['report_id']}")
                    else:
                        if (not base_valid or any(report[field] is not None for field in (
                                "envelope_sha256", "broker_key_id", "trust_registry_version", "broker_verified_at"))
                                or any(event_payload.get(field) is not None for field in (
                                    "envelope_sha256", "broker_key_id", "trust_registry_version", "broker_verified_at"))):
                            differences.append(f"权威订单终态报告证据不一致:{report['report_id']}")
                # Reconstruct the cross-stream broker sequence for each
                # (account, source). FILLS and ORDERS share the source sequence
                # domain; separate table uniqueness constraints alone cannot
                # detect a sequence reused once in each stream. Also verify the
                # per-order cumulative quantity progression at every report.
                fill_quantity_by_id = {row["fill_id"]: int(row["quantity"]) for row in fills}
                stream_records = {}
                for evidence in execution_rows:
                    stream_records.setdefault(evidence["source_id"], []).append(
                        (int(evidence["source_sequence"]), "FILLS", evidence["order_id"],
                         int(evidence["cumulative_filled_quantity"]),
                         fill_quantity_by_id.get(evidence["fill_id"])))
                for report in terminal_rows:
                    stream_records.setdefault(report["source_id"], []).append(
                        (int(report["source_sequence"]), "ORDERS", report["order_id"],
                         int(report["cumulative_filled_quantity"]), None))
                for source_id, records in stream_records.items():
                    seen_sequences = set()
                    cumulative_by_order = {}
                    for sequence, report_type, order_id, cumulative, fill_quantity in sorted(records):
                        if sequence in seen_sequences:
                            differences.append(
                                f"券商跨报告流序号重复:{source_id}:{sequence}")
                        seen_sequences.add(sequence)
                        previous = cumulative_by_order.get(order_id, 0)
                        if report_type == "FILLS":
                            expected = previous + fill_quantity if fill_quantity is not None else None
                            if expected is None or cumulative != expected:
                                differences.append(
                                    f"成交累计数量时间序列不连续:{source_id}:{order_id}:{sequence}")
                            cumulative_by_order[order_id] = cumulative
                        else:
                            if cumulative != previous:
                                differences.append(
                                    f"订单终态累计成交量与此前成交流不一致:{source_id}:{order_id}:{sequence}")
                            cumulative_by_order[order_id] = cumulative
                for commit in commit_rows:
                    try:
                        result_payload = json.loads(commit["result_json"])
                    except Exception:
                        differences.append(f"统一成交结果JSON不可解析:{commit['fill_id']}")
                        continue
                    expected_digest = result_payload.get("portfolio_risk_sha256")
                    if expected_digest is not None:
                        evidence = portfolio_map.get(commit["fill_id"])
                        if (evidence is None or evidence["portfolio_risk_valid"] != 1
                                or evidence["portfolio_risk_sha256"] != expected_digest
                                or evidence["snapshot_sha256"] != result_payload.get("fill_snapshot_sha256")):
                            differences.append(f"成交后组合风险证据缺失或不一致:{commit['fill_id']}")
                try:
                    bmap = {r["fill_id"]: Decimal(r["risk_amount"]) for r in budget_fills}
                    lmap = {r["fill_id"]: Decimal(r["risk_amount"]) for r in fills}
                    if bmap != lmap:
                        differences.append("成交风险金额在订单与预算账本之间不一致")
                except Exception:
                    differences.append("成交风险金额不可解析")
                life_map = {r["fill_id"]: (r["quantity"],r["instrument"],r["side"]) for r in fills}
                acct_map = {r["fill_id"]: (r["quantity"],r["instrument"],r["side"]) for r in accounting_fills}
                if life_map != acct_map:
                    differences.append("成交数量/证券/方向在订单与会计账本之间不一致")
                accounting_detail_map = {r["fill_id"]: r for r in accounting_fills}
                for commit in commit_rows:
                    try:
                        committed_payload = json.loads(commit["result_json"])
                    except Exception:
                        differences.append(f"统一成交结果JSON不可解析:{commit['fill_id']}")
                        continue
                    accounting_detail = accounting_detail_map.get(commit["fill_id"])
                    if accounting_detail is None:
                        differences.append(f"会计成交明细缺失:{commit['fill_id']}")
                        continue
                    # The immutable unified receipt must bind the exact monetary
                    # execution fields, not only quantity/security/direction.
                    # This detects post-commit edits to accounting price, fees,
                    # or execution time that the older cross-book comparison missed.
                    if (committed_payload.get("price") != accounting_detail["price"]
                            or committed_payload.get("fees") != accounting_detail["fees"]
                            or committed_payload.get("executed_at") != accounting_detail["executed_at"]
                            or committed_payload.get("realized_pnl") != accounting_detail["realized_pnl"]):
                        differences.append(
                            f"成交价格/费用/执行时间/单笔已实现盈亏在统一提交与会计账本之间不一致:{commit['fill_id']}"
                        )
                budget_reservation_map = {r["fill_id"]: r["reservation_id"] for r in budget_fills}
                lifecycle_reservation_map = {r["fill_id"]: r["reservation_id"] for r in fills}
                if budget_reservation_map != lifecycle_reservation_map:
                    differences.append("成交关联的预算预留与订单不一致")
                commit_order_map = {r["fill_id"]: r["order_id"] for r in commit_rows}
                lifecycle_order_map = {r["fill_id"]: r["order_id"] for r in fills}
                if commit_order_map != lifecycle_order_map:
                    differences.append("统一提交记录关联订单不一致")
                for reservation in reservations:
                    if reservation["status"] == "UNKNOWN":
                        differences.append(
                            f"存在未解决的UNKNOWN风险预留:{reservation['reservation_id']}"
                        )
                    try:
                        amount, remaining, committed = map(Decimal, (reservation["amount"], reservation["remaining"], reservation["committed"]))
                        # SQLite SUM over TEXT may coerce through binary float; sum
                        # exact Decimal strings in Python to avoid false audit locks.
                        posted = sum((Decimal(r[0]) for r in db.execute(
                            "SELECT risk_amount FROM fills WHERE reservation_id=?", (reservation["reservation_id"],)
                        ).fetchall()), Decimal("0"))
                        if not all(x.is_finite() for x in (amount,remaining,committed,posted)) or min(amount,remaining,committed,posted) < 0:
                            differences.append(f"预算预留数值非法:{reservation['reservation_id']}")
                        elif committed != posted or remaining + committed > amount:
                            differences.append(f"预算预留累计/成交不一致:{reservation['reservation_id']}")
                    except Exception:
                        differences.append(f"预算预留不可解析:{reservation['reservation_id']}")
                for row in db.execute("SELECT * FROM budget_limits WHERE account_id=?", (account_id,)).fetchall():
                    try:
                        limit, reserved, committed = map(Decimal,(row["limit_amount"],row["reserved_amount"],row["committed_amount"]))
                        if not all(x.is_finite() for x in (limit,reserved,committed)) or min(limit,reserved,committed)<0 or reserved+committed>limit:
                            differences.append(f"预算层级余额非法/超限:{row['scope']}:{row['scope_key']}")
                        if row["scope"] == "ACCOUNT":
                            rs = [r for r in reservations]
                        elif row["scope"] == "ASSET":
                            rs = [r for r in reservations if r["asset_type"] == row["scope_key"]]
                        else:
                            rs = [r for r in reservations if r["strategy_id"] == row["scope_key"]]
                        expected_reserved = sum((Decimal(r["remaining"]) for r in rs), Decimal("0"))
                        expected_committed = sum((Decimal(r["committed"]) for r in rs), Decimal("0"))
                        if reserved != expected_reserved or committed != expected_committed:
                            differences.append(f"预算层级汇总与预留账不一致:{row['scope']}:{row['scope_key']}")
                    except Exception:
                        differences.append(f"预算层级数值不可解析:{row['scope']}:{row['scope_key']}")
                for lot in db.execute("SELECT * FROM accounting_lots WHERE account_id=?", (account_id,)).fetchall():
                    try:
                        unit_cost=Decimal(lot["unit_cost"])
                        if lot["quantity"]<=0 or not unit_cost.is_finite() or unit_cost<=0:
                            differences.append(f"持仓批次非法:{lot['lot_id']}")
                    except Exception:
                        differences.append(f"持仓批次成本不可解析:{lot['lot_id']}")
            status = "PASS" if not differences else "MISMATCH"
            if differences:
                reason = ";".join(differences)
                db.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP", (account_id,reason))
            db.execute("INSERT INTO internal_audit_runs(account_id,status,differences) VALUES(?,?,?)",
                       (account_id,status,json.dumps(differences,ensure_ascii=False,separators=(",",":"))))
            locked = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?",(account_id,)).fetchone()
            risk_locked = db.execute("SELECT locked FROM risk_control_locks WHERE account_id=?",(account_id,)).fetchone()
            db.commit()
        return {"account_id":account_id,"status":status,"locked":bool((locked and locked[0]) or (risk_locked and risk_locked[0])),
                "differences":tuple(differences),"counts":counts}

    def post_fill(self, *, order_id: str, fill_id: str, quantity: int,
                  risk_amount, price, fees, executed_at: datetime,
                  risk_inputs: dict | None = None, fill_snapshot: PortfolioSnapshot | None = None,
                  execution_report: ExecutionReport | None = None,
                  buy_lot_size: int = 100) -> dict:
        if not isinstance(order_id, str) or not order_id.strip() or len(order_id) > 128:
            raise ValueError("order_id无效")
        if not isinstance(fill_id, str) or not fill_id.strip() or len(fill_id) > 128:
            raise ValueError("fill_id无效")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValueError("quantity必须为正整数")
        if isinstance(buy_lot_size, bool) or not isinstance(buy_lot_size, int) or buy_lot_size <= 0:
            raise ValueError("buy_lot_size必须为正整数")
        risk = _decimal(risk_amount, "risk_amount", positive=True)
        px = _decimal(price, "price", positive=True)
        if self.risk_revaluation_service is None or not isinstance(risk_inputs, dict):
            raise PermissionError("成交写入必须提供中央风险重估服务及完整重估输入；拒绝调用方自报风险")
        if self.execution_report_verifier is None or not callable(getattr(self.execution_report_verifier, "verify", None)):
            raise PermissionError("成交入账必须配置独立成交执行报告验证器")
        if not isinstance(execution_report, ExecutionReport):
            raise PermissionError("成交入账必须提供独立来源签名的成交执行报告")
        if (self.fill_snapshot_verifier is None or not callable(getattr(self.fill_snapshot_verifier, "verify", None))
                or not isinstance(fill_snapshot, PortfolioSnapshot)):
            raise PermissionError("成交入账必须提供独立验证的成交阶段账户快照；拒绝沿用下单时快照")
        if isinstance(self.max_fill_snapshot_age_seconds, bool) or not isinstance(self.max_fill_snapshot_age_seconds, int) or self.max_fill_snapshot_age_seconds <= 0:
            raise RuntimeError("成交快照有效期配置无效")
        now = float(self.clock())
        observed = float(fill_snapshot.observed_at) if isinstance(fill_snapshot.observed_at, (int, float)) and not isinstance(fill_snapshot.observed_at, bool) else float("nan")
        if not math.isfinite(now) or not math.isfinite(observed) or now - observed < -5 or now - observed > self.max_fill_snapshot_age_seconds:
            raise ValueError("成交阶段账户快照过期或时间无效")
        if (not fill_snapshot.account_id or not fill_snapshot.source_id or not fill_snapshot.nonce
                or fill_snapshot.content_sha256 != snapshot_content_sha256(fill_snapshot)):
            raise ValueError("成交阶段账户快照身份或内容哈希无效")
        try:
            snapshot_verified = self.fill_snapshot_verifier.verify(fill_snapshot)
        except Exception as exc:
            raise PermissionError("成交阶段账户快照来源验证异常") from exc
        if snapshot_verified is not True:
            raise PermissionError("成交阶段账户快照来源身份/签名验证失败")
        # The fill snapshot is explicitly POST-FILL. The risk engine receives the
        # pre-fill positions, which are reconciled against the accounting lots under
        # the write lock below. The post-fill snapshot independently proves the
        # resulting quantity book and carries the complete look-through risk inputs.
        if str(risk_inputs.get("account_equity")) != str(fill_snapshot.account_equity):
            raise ValueError("风险重估账户净资产与独立成交阶段快照不一致")
        portfolio_inputs = fill_snapshot.portfolio_risk_inputs
        if not isinstance(portfolio_inputs, PortfolioRiskInputs):
            raise ValueError("成交阶段快照缺少完整ETF穿透、行业主题、相关性和流动性证据")
        from datetime import timezone
        from .risk_exposure import Holding
        observed_day = datetime.fromtimestamp(observed, timezone.utc).date()
        if portfolio_inputs.as_of != observed_day:
            raise ValueError("成交阶段组合风险证据日期与账户快照日期不一致")
        post_positions = tuple(fill_snapshot.positions)
        post_position_map = {p.instrument: p for p in post_positions}
        if len(post_position_map) != len(post_positions):
            raise ValueError("成交后账户快照存在重复证券")
        if any(not p.instrument or isinstance(p.quantity, bool) or not isinstance(p.quantity, int) or p.quantity <= 0
               for p in post_positions):
            raise ValueError("成交后账户快照持仓数量无效")
        position_values = {p.instrument: Decimal(p.quantity) * _decimal(p.market_price, "成交后持仓现价", positive=True)
                           for p in post_positions}
        holding_values = {h.code: h.market_value for h in portfolio_inputs.holdings}
        if len(holding_values) != len(portfolio_inputs.holdings) or position_values != holding_values:
            raise ValueError("成交后组合穿透持仓与独立账户持仓快照不一致")
        portfolio_report = assess_unified_portfolio_risk(
            portfolio_inputs.holdings, portfolio_inputs.etf_components,
            security_metadata=portfolio_inputs.security_metadata,
            liquidity=portfolio_inputs.liquidity, correlations=portfolio_inputs.correlations,
            as_of=portfolio_inputs.as_of, limits=portfolio_inputs.limits)
        pre_positions = tuple(risk_inputs.get("positions", ()))
        if any(not hasattr(p, "instrument") or not hasattr(p, "quantity") for p in pre_positions):
            raise ValueError("成交前风险持仓输入无效")
        if len({p.instrument for p in pre_positions}) != len(pre_positions):
            raise ValueError("成交前风险持仓证券重复")
        revaluation = self.risk_revaluation_service.revalue(**risk_inputs, claimed_risk_amount=risk)
        if not revaluation.allowed or revaluation.incremental_risk_charge != risk:
            raise ValueError("中央风险重估未通过或成交风险金额与重估结果不一致")
        if (risk_inputs.get("quantity") != quantity or risk_inputs.get("price") is None
                or _decimal(risk_inputs["price"], "重估价格", positive=True) != px):
            raise ValueError("成交数量/价格与中央风险重估输入不一致")
        fee = _decimal(fees, "fees", nonnegative=True)
        if not isinstance(executed_at, datetime) or executed_at.tzinfo is None or executed_at.utcoffset() is None:
            raise ValueError("executed_at必须带时区")
        timestamp, trade_day = executed_at.isoformat(), executed_at.date().isoformat()
        payload = {"order_id": order_id, "fill_id": fill_id, "quantity": quantity,
                   "risk_amount": str(risk), "price": str(px), "fees": str(fee),
                   "fill_snapshot_sha256": fill_snapshot.content_sha256,
                   "fill_snapshot_nonce": fill_snapshot.nonce,
                   "portfolio_risk_sha256": portfolio_report.evidence_digest,
                   "executed_at": timestamp, "buy_lot_size": buy_lot_size,
                   "risk_revaluation_digest": revaluation.digest,
                   "risk_policy_id": revaluation.policy_id,
                   "risk_policy_version": revaluation.policy_version,
                   "risk_policy_sha256": revaluation.policy_sha256,
                   "execution_report_sha256": execution_report.content_sha256,
                   "execution_source_id": execution_report.source_id,
                   "broker_execution_id": execution_report.broker_execution_id,
                   "execution_source_sequence": execution_report.source_sequence}
        digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            tx_now = float(self.clock())
            tx_age = tx_now - observed
            if not math.isfinite(tx_now) or tx_age < -5 or tx_age > self.max_fill_snapshot_age_seconds:
                db.rollback(); raise ValueError("成交阶段账户快照在事务提交前过期")
            try:
                tx_verified = self.fill_snapshot_verifier.verify(fill_snapshot)
            except Exception as exc:
                db.rollback(); raise PermissionError("事务内成交阶段快照复核异常") from exc
            if tx_verified is not True:
                db.rollback(); raise PermissionError("事务内成交阶段快照复核失败")
            prior = db.execute("SELECT * FROM unified_fill_commits WHERE fill_id=?", (fill_id,)).fetchone()
            order = db.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (order_id,)).fetchone()
            if order is None:
                db.rollback(); raise KeyError("订单不存在")
            if fill_snapshot.account_id != order["account_id"]:
                db.rollback(); raise ValueError("成交阶段快照账户与订单账户不一致")
            if not prior:
                used_nonce = db.execute("SELECT fill_id,content_sha256 FROM fill_snapshot_nonces WHERE account_id=? AND nonce=?", (fill_snapshot.account_id, fill_snapshot.nonce)).fetchone()
                if used_nonce:
                    db.rollback(); raise ValueError("成交阶段账户快照 nonce 已使用，拒绝重放")
                if int(order["filled_quantity"]) + quantity > int(order["quantity"]):
                    db.rollback(); raise ValueError("累计成交数量超过订单数量")
            prior_quantity = (execution_report.cumulative_filled_quantity - quantity
                              if prior and isinstance(execution_report.cumulative_filled_quantity, int)
                              else int(order["filled_quantity"]))
            try:
                report_digest, verification_receipt = verify_execution_report(
                    report=execution_report, verifier=self.execution_report_verifier,
                    account_id=order["account_id"], order_id=order_id,
                    instrument=order["instrument"], side=order["side"],
                    quantity=quantity, price=px, fees=fee, executed_at=executed_at,
                    prior_cumulative_quantity=prior_quantity, include_receipt=True)
            except Exception:
                db.rollback()
                raise
            quarantine_payload = json.dumps(
                execution_report_payload(execution_report), sort_keys=True,
                separators=(",", ":"), ensure_ascii=False,
            ).encode("utf-8")
            quarantine_payload_sha256 = sha256(quarantine_payload).hexdigest()
            quarantine_envelope_sha256 = (
                sha256(execution_report.signed_envelope).hexdigest()
                if execution_report.signed_envelope is not None else None
            )
            if quarantine_payload_sha256 != report_digest:
                db.rollback()
                raise PermissionError("隔离成交证据规范化摘要不一致，拒绝保存")
            broker_key_id = trust_registry_version = broker_verified_at = broker_envelope_sha256 = None
            if execution_report.signed_envelope is not None:
                if verification_receipt is None:
                    db.rollback()
                    raise PermissionError("含原始券商签名信封的成交必须持久化独立验签收据")
                verified_at = getattr(verification_receipt, "verified_at", None)
                key_id = getattr(verification_receipt, "key_id", None)
                registry_version = getattr(verification_receipt, "registry_version", None)
                envelope_digest = getattr(verification_receipt, "envelope_sha256", None)
                if (not isinstance(key_id, str) or not key_id.strip()
                        or isinstance(registry_version, bool) or not isinstance(registry_version, int)
                        or registry_version < 1
                        or not isinstance(verified_at, datetime) or verified_at.tzinfo is None
                        or verified_at.utcoffset() is None
                        or not isinstance(envelope_digest, str) or len(envelope_digest) != 64
                        or envelope_digest != sha256(execution_report.signed_envelope).hexdigest()):
                    db.rollback()
                    raise PermissionError("券商验签收据字段无效或与原始信封不一致")
                broker_key_id = key_id
                trust_registry_version = registry_version
                broker_verified_at = verified_at.astimezone(timezone.utc).isoformat()
                broker_envelope_sha256 = envelope_digest
            elif verification_receipt is not None:
                db.rollback()
                raise PermissionError("无原始券商签名信封不得接受券商验签收据")
            if prior:
                evidence = db.execute("SELECT report_sha256 FROM execution_report_evidence WHERE fill_id=?", (fill_id,)).fetchone()
                if (prior["order_id"] != order_id or prior["payload_sha256"] != digest
                        or evidence is None or evidence["report_sha256"] != report_digest):
                    db.rollback(); raise ValueError("统一成交ID幂等冲突或成交报告证据不一致")
                db.commit()
                return json.loads(prior["result_json"])
            # Enforce one monotonic source sequence across fill and terminal
            # reports for each (account, source). A cancel/reject report must not
            # be followed by acceptance of an older fill report, and vice versa.
            latest_sequence = db.execute(
                """SELECT MAX(source_sequence) FROM (
                       SELECT source_sequence FROM execution_report_evidence
                       WHERE account_id=? AND source_id=?
                       UNION ALL
                       SELECT source_sequence FROM lifecycle_authoritative_reports
                       WHERE account_id=? AND source_id=?
                       UNION ALL
                       SELECT source_sequence FROM execution_report_quarantine
                       WHERE account_id=? AND source_id=?
                   )""",
                (order["account_id"], execution_report.source_id,
                 order["account_id"], execution_report.source_id,
                 order["account_id"], execution_report.source_id)).fetchone()[0]
            if latest_sequence is not None and execution_report.source_sequence <= int(latest_sequence):
                reason = "成交来源序号非单调递增，报告进入隔离并冻结账户"
                db.execute("INSERT INTO execution_report_quarantine(fill_id,account_id,order_id,source_id,broker_execution_id,source_sequence,cumulative_filled_quantity,report_sha256,reason,evidence_payload,evidence_payload_sha256,signed_envelope,signed_envelope_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fill_id, order["account_id"], order_id, execution_report.source_id,
                     execution_report.broker_execution_id, execution_report.source_sequence,
                     execution_report.cumulative_filled_quantity, report_digest, reason,
                     quarantine_payload, quarantine_payload_sha256, execution_report.signed_envelope, quarantine_envelope_sha256))
                db.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                           (order["account_id"], reason))
                db.commit()
                raise RuntimeError(reason)
            duplicate_report = db.execute(
                """SELECT fill_id FROM execution_report_evidence
                   WHERE account_id=? AND source_id=? AND (broker_execution_id=? OR nonce=?)
                   UNION ALL
                   SELECT fill_id FROM execution_report_quarantine
                   WHERE account_id=? AND source_id=? AND broker_execution_id=?""",
                (order["account_id"], execution_report.source_id,
                 execution_report.broker_execution_id, execution_report.nonce,
                 order["account_id"], execution_report.source_id,
                 execution_report.broker_execution_id)).fetchone()
            if duplicate_report:
                reason = "券商成交执行ID或报告nonce重复，报告进入隔离并触发账户对账冻结"
                db.execute("INSERT INTO execution_report_quarantine(fill_id,account_id,order_id,source_id,broker_execution_id,source_sequence,cumulative_filled_quantity,report_sha256,reason,evidence_payload,evidence_payload_sha256,signed_envelope,signed_envelope_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fill_id, order["account_id"], order_id, execution_report.source_id,
                     execution_report.broker_execution_id, execution_report.source_sequence,
                     execution_report.cumulative_filled_quantity, report_digest, reason,
                     quarantine_payload, quarantine_payload_sha256, execution_report.signed_envelope, quarantine_envelope_sha256))
                db.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                           (order["account_id"], reason))
                db.commit()
                raise RuntimeError(reason)
            if (risk_inputs.get("instrument") != order["instrument"]
                    or risk_inputs.get("side") != order["side"]
                    or risk_inputs.get("quantity") != quantity):
                db.rollback(); raise ValueError("中央风险重估的证券/方向/数量与订单成交不一致")
            if (revaluation.policy_id != order["policy_id"]
                    or revaluation.policy_version != order["policy_version"]
                    or revaluation.policy_sha256 != order["policy_sha256"]):
                db.rollback(); raise ValueError("中央风险政策版本与订单预留绑定版本不一致")
            if order["status"] == "CANCELLED":
                # A verified late fill contradicts the terminal cancel. Do not
                # book it into positions without the full reconciliation path,
                # but immediately re-freeze the order's entire uncommitted risk
                # reserve. The account lock blocks new orders; the re-held amount
                # also makes the central budget ledger reflect the contingent
                # exposure instead of making released capacity look spendable.
                reason = "已确认撤单后收到经来源验证的迟到成交回报；实际成交与撤单状态冲突，进入隔离并冻结账户"
                reservation = db.execute(
                    "SELECT * FROM reservations WHERE reservation_id=?",
                    (order["reservation_id"],),
                ).fetchone()
                if reservation is None:
                    db.rollback()
                    raise RuntimeError("迟到成交关联预算预留缺失，无法建立风险冻结")
                amount = Decimal(reservation["amount"])
                committed = Decimal(reservation["committed"])
                if (not amount.is_finite() or not committed.is_finite()
                        or amount < 0 or committed < 0 or committed > amount):
                    db.rollback()
                    raise RuntimeError("迟到成交关联预算金额异常，无法建立风险冻结")
                late_fill_hold = amount - committed
                already_held = Decimal(reservation["remaining"])
                if (not already_held.is_finite() or already_held < 0
                        or already_held > late_fill_hold):
                    db.rollback()
                    raise RuntimeError("迟到成交预算已冻结金额与预留余额不一致")
                # Multiple distinct late fills can arrive while the account is
                # locked. Re-hold only the shortfall, never the full reservation
                # repeatedly. The reservation's remaining amount is the
                # per-order idempotency anchor for this containment operation.
                additional_hold = late_fill_hold - already_held
                if additional_hold > 0:
                    for scope, key in (
                        ("ACCOUNT", "*"),
                        ("ASSET", reservation["asset_type"]),
                        ("STRATEGY", reservation["strategy_id"]),
                    ):
                        budget = db.execute(
                            "SELECT reserved_amount FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?",
                            (order["account_id"], scope, key),
                        ).fetchone()
                        if budget is None:
                            db.rollback()
                            raise RuntimeError("迟到成交风险冻结缺少层级预算账本")
                        db.execute(
                            "UPDATE budget_limits SET reserved_amount=? WHERE account_id=? AND scope=? AND scope_key=?",
                            (str(Decimal(budget["reserved_amount"]) + additional_hold),
                             order["account_id"], scope, key),
                        )
                db.execute(
                    "UPDATE reservations SET remaining=?,status='UNKNOWN' WHERE reservation_id=?",
                    (str(late_fill_hold), order["reservation_id"]),
                )
                if additional_hold > 0:
                    RiskBudgetLedger._event(
                        db, "LATE_FILL_QUARANTINE_RISK_REHELD", order["account_id"],
                        order["reservation_id"], fill_id,
                        {"reheld_uncommitted_risk": str(additional_hold),
                         "target_uncommitted_risk_hold": str(late_fill_hold),
                         "previously_held": str(already_held),
                         "original_reservation": str(amount),
                         "already_committed": str(committed),
                         "reason": reason, "execution_report_sha256": report_digest},
                    )
                db.execute("INSERT INTO execution_report_quarantine(fill_id,account_id,order_id,source_id,broker_execution_id,source_sequence,cumulative_filled_quantity,report_sha256,reason,evidence_payload,evidence_payload_sha256,signed_envelope,signed_envelope_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fill_id, order["account_id"], order_id, execution_report.source_id,
                     execution_report.broker_execution_id, execution_report.source_sequence,
                     execution_report.cumulative_filled_quantity, report_digest, reason,
                     quarantine_payload, quarantine_payload_sha256, execution_report.signed_envelope, quarantine_envelope_sha256))
                db.execute("INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                           (order["account_id"], reason))
                db.execute("INSERT INTO lifecycle_events(order_id,account_id,event_type,event_key,payload) VALUES(?,?,?,?,?)",
                           (order_id, order["account_id"], "LATE_FILL_AFTER_CANCEL_QUARANTINED", fill_id,
                            json.dumps({"fill_id": fill_id, "quantity": quantity, "reason": reason,
                                        "target_uncommitted_risk_hold": str(late_fill_hold),
                                        "additional_risk_reheld": str(additional_hold),
                                        "execution_report_sha256": report_digest}, sort_keys=True)))
                db.commit()
                raise RuntimeError("撤单后迟到成交触发账户对账冻结；未丢弃真实成交证据，已重新冻结未占用风险预算，等待独立对账")
            if order["status"] not in {"ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING", "UNKNOWN"}:
                db.rollback(); raise ValueError("订单状态不允许成交入账")
            if order["filled_quantity"] + quantity > order["quantity"]:
                db.rollback(); raise ValueError("累计成交数量超过订单数量")
            reservation = db.execute("SELECT * FROM reservations WHERE reservation_id=?", (order["reservation_id"],)).fetchone()
            if reservation is None or reservation["status"] not in {"OPEN", "PARTIALLY_FILLED", "UNKNOWN"}:
                db.rollback(); raise RuntimeError("预算预留状态不一致")
            account_id = order["account_id"]
            lock = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (account_id,)).fetchone()
            if lock and lock["locked"]:
                db.rollback(); raise RuntimeError("账户已被一致性审计锁定，禁止成交入账")
            risk_lock = db.execute("SELECT locked FROM risk_control_locks WHERE account_id=?", (account_id,)).fetchone()
            if risk_lock and risk_lock["locked"]:
                db.rollback(); raise RuntimeError("账户已被组合风险控制锁定，禁止成交入账")
            # Reconcile the supplied pre-fill risk positions to the actual paper
            # accounting lots, then prove the independently attested snapshot is the
            # exact post-fill quantity state. This closes stale/pre-order snapshot use.
            lot_rows = db.execute("SELECT instrument,COALESCE(SUM(quantity),0) AS quantity FROM accounting_lots WHERE account_id=? GROUP BY instrument", (account_id,)).fetchall()
            current_quantities = {row["instrument"]: int(row["quantity"]) for row in lot_rows if int(row["quantity"]) > 0}
            risk_quantities = {p.instrument: p.quantity for p in pre_positions if p.quantity > 0}
            if risk_quantities != current_quantities:
                db.rollback(); raise ValueError("中央风险重估的成交前持仓数量与会计账本不一致")
            expected_post = dict(current_quantities)
            current_target = expected_post.get(order["instrument"], 0)
            if order["side"] == "BUY":
                expected_post[order["instrument"]] = current_target + quantity
            else:
                if quantity > current_target:
                    db.rollback(); raise ValueError("卖出成交数量超过会计账本持仓")
                remaining_target = current_target - quantity
                if remaining_target:
                    expected_post[order["instrument"]] = remaining_target
                else:
                    expected_post.pop(order["instrument"], None)
            actual_post = {p.instrument: p.quantity for p in post_positions}
            if actual_post != expected_post:
                db.rollback(); raise ValueError("独立成交后快照数量与成交后会计持仓预期不一致")
            # Non-target securities must retain the same independently attested
            # mark/stop values used by the central stop-risk calculation.
            pre_map = {p.instrument: p for p in pre_positions}
            for symbol, post_position in post_position_map.items():
                if symbol == order["instrument"]:
                    continue
                pre_position = pre_map.get(symbol)
                if pre_position is None or (pre_position.market_price != post_position.market_price
                        or pre_position.stop_price != post_position.stop_price
                        or pre_position.sellable_quantity != post_position.sellable_quantity):
                    db.rollback(); raise ValueError("非交易标的风险价格/可卖数量与成交后独立快照不一致")
            target_pre = pre_map.get(order["instrument"])
            target_post = post_position_map.get(order["instrument"])
            if target_post is not None and target_pre is not None:
                expected_sellable = target_pre.sellable_quantity if order["side"] == "BUY" else target_pre.sellable_quantity - quantity
                if (target_post.market_price != target_pre.market_price
                        or target_post.stop_price != target_pre.stop_price
                        or target_post.sellable_quantity != expected_sellable):
                    db.rollback(); raise ValueError("交易标的成交后价格/可卖数量与独立快照不一致")
            elif target_post is not None and order["side"] == "BUY" and target_pre is None:
                if target_post.sellable_quantity != 0:
                    db.rollback(); raise ValueError("A股新买入持仓不得在成交快照中立即计为可卖")
            # Re-run all risk calculations while holding the SQLite write lock and
            # verify the snapshot digest again immediately before any ledger writes.
            if fill_snapshot.content_sha256 != snapshot_content_sha256(fill_snapshot):
                db.rollback(); raise ValueError("成交阶段快照在事务内发生变化")
            tx_portfolio = assess_unified_portfolio_risk(
                portfolio_inputs.holdings, portfolio_inputs.etf_components,
                security_metadata=portfolio_inputs.security_metadata,
                liquidity=portfolio_inputs.liquidity, correlations=portfolio_inputs.correlations,
                as_of=portfolio_inputs.as_of, limits=portfolio_inputs.limits)
            if not tx_portfolio.valid or tx_portfolio.evidence_digest != portfolio_report.evidence_digest:
                reason = ("成交后统一组合风险超限/证据异常：" + "; ".join(tx_portfolio.blockers)) if not tx_portfolio.valid else "成交阶段组合风险证据在事务内发生变化"
                db.execute("INSERT INTO risk_control_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP", (account_id, reason))
                db.execute("INSERT INTO risk_control_events(account_id,event_type,reason,evidence_sha256) VALUES(?,?,?,?)",
                           (account_id, "POST_FILL_PORTFOLIO_RISK_BLOCK", reason, fill_snapshot.content_sha256))
                db.commit()
                raise ValueError("成交后统一组合风险闸门触发账户冻结：" + reason)
            tx_revaluation = self.risk_revaluation_service.revalue(**risk_inputs, claimed_risk_amount=risk)
            if (not tx_revaluation.allowed or tx_revaluation.digest != revaluation.digest
                    or tx_revaluation.incremental_risk_charge != risk):
                db.rollback(); raise ValueError("事务内中央风险重估复核失败或结果发生变化")
            if order["instrument"] == "" or order["side"] not in {"BUY", "SELL"}:
                db.rollback(); raise RuntimeError("订单证券或方向无效")
            if risk > Decimal(reservation["remaining"]):
                db.rollback(); raise ValueError("成交风险超过预留余额")
            # Ensure all three hierarchical budget rows can be debited.
            scopes = (("ACCOUNT", "*"), ("ASSET", reservation["asset_type"]), ("STRATEGY", reservation["strategy_id"]))
            for scope, key in scopes:
                row = db.execute("SELECT * FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?", (account_id, scope, key)).fetchone()
                if row is None or Decimal(row["reserved_amount"]) < risk:
                    db.rollback(); raise RuntimeError("预算层级预留账不一致")
            # Accounting preconditions and posting, on this same connection.
            acct = db.execute("SELECT * FROM accounting_accounts WHERE account_id=?", (account_id,)).fetchone()
            if acct is None:
                db.rollback(); raise KeyError("会计账户不存在")
            if order["side"] == "BUY" and quantity % buy_lot_size:
                db.rollback(); raise ValueError("买入数量不符合指定交易单位")
            cash = Decimal(acct["cash"]); gross = px * quantity; realized = Decimal("0")
            if order["side"] == "BUY":
                debit = gross + fee
                if debit > cash:
                    db.rollback(); raise ValueError("现金不足，拒绝统一成交")
                cash_after = cash - debit
                unit_cost = debit / quantity
                lot_id = sha256(f"{account_id}|{fill_id}".encode()).hexdigest()
                db.execute("INSERT INTO accounting_lots(lot_id,account_id,instrument,quantity,unit_cost,bought_on,source_fill_id) VALUES(?,?,?,?,?,?,?)",
                           (lot_id, account_id, order["instrument"], quantity, str(unit_cost), trade_day, fill_id))
            else:
                proceeds = gross - fee
                if proceeds < 0:
                    db.rollback(); raise ValueError("卖出费用不得超过成交金额")
                lots = db.execute("SELECT * FROM accounting_lots WHERE account_id=? AND instrument=? AND bought_on<? ORDER BY bought_on,created_at,lot_id",
                                  (account_id, order["instrument"], trade_day)).fetchall()
                if sum(x["quantity"] for x in lots) < quantity:
                    db.rollback(); raise ValueError("可卖数量不足或违反A股T+1")
                remaining_qty, cost = quantity, Decimal("0")
                for lot in lots:
                    take = min(remaining_qty, lot["quantity"])
                    cost += Decimal(lot["unit_cost"]) * take
                    if take == lot["quantity"]:
                        db.execute("DELETE FROM accounting_lots WHERE lot_id=?", (lot["lot_id"],))
                    else:
                        db.execute("UPDATE accounting_lots SET quantity=quantity-? WHERE lot_id=?", (take, lot["lot_id"]))
                    remaining_qty -= take
                    if not remaining_qty: break
                realized = proceeds - cost
                cash_after = cash + proceeds
                db.execute("UPDATE accounting_accounts SET realized_pnl=? WHERE account_id=?", (str(Decimal(acct["realized_pnl"]) + realized), account_id))
            db.execute("UPDATE accounting_accounts SET cash=? WHERE account_id=?", (str(cash_after), account_id))
            account_digest = sha256(json.dumps(payload | {"account_id": account_id}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            db.execute("INSERT INTO accounting_fills(fill_id,account_id,instrument,side,quantity,price,fees,executed_at,payload_sha256,realized_pnl) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (fill_id, account_id, order["instrument"], order["side"], quantity, str(px), str(fee), timestamp, account_digest, str(realized)))
            db.execute("INSERT INTO accounting_events(account_id,fill_id,event_type,payload) VALUES(?,?,?,?)",
                       (account_id, fill_id, "UNIFIED_FILL_POSTED", json.dumps(payload | {"cash_before": str(cash), "cash_after": str(cash_after), "realized_pnl": str(realized)}, sort_keys=True)))
            # Budget transfer reserved -> committed across all hierarchy levels.
            for scope, key in scopes:
                row = db.execute("SELECT * FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?", (account_id, scope, key)).fetchone()
                db.execute("UPDATE budget_limits SET reserved_amount=?,committed_amount=? WHERE account_id=? AND scope=? AND scope_key=?",
                           (str(Decimal(row["reserved_amount"]) - risk), str(Decimal(row["committed_amount"]) + risk), account_id, scope, key))
            remaining_risk = Decimal(reservation["remaining"]) - risk
            committed = Decimal(reservation["committed"]) + risk
            new_filled = order["filled_quantity"] + quantity
            complete = new_filled == order["quantity"]
            if complete and remaining_risk > 0:
                for scope, key in scopes:
                    row = db.execute("SELECT reserved_amount FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?", (account_id, scope, key)).fetchone()
                    if row is None or Decimal(row["reserved_amount"]) < remaining_risk:
                        db.rollback(); raise RuntimeError("完整成交释放剩余预算时账本不一致")
                    db.execute("UPDATE budget_limits SET reserved_amount=? WHERE account_id=? AND scope=? AND scope_key=?",
                               (str(Decimal(row["reserved_amount"]) - remaining_risk), account_id, scope, key))
                remaining_risk = Decimal("0")
            reservation_status = "COMPLETED" if complete or remaining_risk == 0 else ("UNKNOWN" if reservation["status"] == "UNKNOWN" else "PARTIALLY_FILLED")
            db.execute("UPDATE reservations SET remaining=?,committed=?,status=? WHERE reservation_id=?",
                       (str(remaining_risk), str(committed), reservation_status, order["reservation_id"]))
            budget_hash = sha256(f"{order['reservation_id']}|{fill_id}|{risk}".encode()).hexdigest()
            db.execute("INSERT INTO fills(fill_id,reservation_id,risk_amount,payload_sha256) VALUES(?,?,?,?)", (fill_id, order["reservation_id"], str(risk), budget_hash))
            RiskBudgetLedger._event(db, "UNIFIED_FILL_COMMITTED", account_id, order["reservation_id"], fill_id,
                                    {"risk_amount": str(risk), "remaining": str(remaining_risk)})
            lifecycle_hash = sha256(f"{order_id}|{fill_id}|{quantity}|{risk}".encode()).hexdigest()
            db.execute("INSERT INTO lifecycle_fills(fill_id,order_id,quantity,risk_amount,payload_sha256) VALUES(?,?,?,?,?)",
                       (fill_id, order_id, quantity, str(risk), lifecycle_hash))
            # A fill received while cancellation is pending does not cancel the
            # outstanding cancel request. Keep CANCEL_PENDING until an
            # authoritative cancel confirmation (or a complete fill) resolves it.
            # Otherwise a partial fill overwrites the state and the remaining
            # quantity can no longer be released through confirm_cancel().
            if complete:
                order_status = "FILLED"
            elif order["status"] in {"UNKNOWN", "CANCEL_PENDING"}:
                order_status = order["status"]
            else:
                order_status = "PARTIALLY_FILLED"
            db.execute("UPDATE lifecycle_orders SET filled_quantity=?,status=?,updated_at=CURRENT_TIMESTAMP WHERE order_id=?",
                       (new_filled, order_status, order_id))
            OrderLifecycleLedger._event(db, order_id, account_id, "UNIFIED_FILL_COMMITTED", fill_id,
                                        {"quantity": quantity, "risk_amount": str(risk), "filled_quantity": new_filled})
            result = {"fill_id": fill_id, "order_id": order_id, "account_id": account_id,
                      "quantity": quantity, "price": str(px), "fees": str(fee),
                      "executed_at": timestamp,
                      "risk_amount": str(risk), "cash_after": str(cash_after),
                      "realized_pnl": str(realized), "order_status": order_status,
                      "reservation_status": reservation_status,
                      "risk_revaluation_digest": revaluation.digest,
                      "portfolio_risk_sha256": portfolio_report.evidence_digest,
                      "fill_snapshot_sha256": fill_snapshot.content_sha256,
                      "risk_policy_id": revaluation.policy_id,
                      "risk_policy_version": revaluation.policy_version,
                      "execution_report_sha256": report_digest,
                      "execution_source_id": execution_report.source_id,
                      "broker_execution_id": execution_report.broker_execution_id,
                      "execution_source_sequence": execution_report.source_sequence,
                      "cumulative_filled_quantity": execution_report.cumulative_filled_quantity,
                      "broker_key_id": broker_key_id,
                      "trust_registry_version": trust_registry_version,
                      "broker_verified_at": broker_verified_at,
                      "broker_envelope_sha256": broker_envelope_sha256}
            db.execute("INSERT INTO fill_snapshot_nonces(account_id,nonce,content_sha256,fill_id,source_id,observed_at) VALUES(?,?,?,?,?,?)",
                       (fill_snapshot.account_id, fill_snapshot.nonce, fill_snapshot.content_sha256, fill_id,
                        fill_snapshot.source_id, observed))
            db.execute("INSERT INTO unified_fill_commits(fill_id,order_id,payload_sha256,result_json) VALUES(?,?,?,?)",
                       (fill_id, order_id, digest, json.dumps(result, sort_keys=True)))
            db.execute("""INSERT INTO execution_report_evidence(
                fill_id,account_id,order_id,source_id,broker_execution_id,source_sequence,
                cumulative_filled_quantity,report_sha256,nonce,executed_at,
                signed_envelope,broker_envelope_sha256,broker_key_id,
                trust_registry_version,broker_verified_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (fill_id, account_id, order_id, execution_report.source_id,
                 execution_report.broker_execution_id, execution_report.source_sequence,
                 execution_report.cumulative_filled_quantity, report_digest,
                 execution_report.nonce, execution_report.executed_at.astimezone(timezone.utc).isoformat(),
                 execution_report.signed_envelope, broker_envelope_sha256,
                 broker_key_id, trust_registry_version, broker_verified_at))
            db.execute("INSERT INTO fill_portfolio_risk_evidence(fill_id,account_id,order_id,snapshot_sha256,portfolio_risk_sha256,portfolio_risk_valid) VALUES(?,?,?,?,?,1)",
                       (fill_id, account_id, order_id, fill_snapshot.content_sha256, portfolio_report.evidence_digest))
            db.commit()
            return result

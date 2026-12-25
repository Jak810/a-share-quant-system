"""PAPER-only one-time risk authorization over atomic controlled-order creation.

This module never issues MANUAL_LIVE or PRODUCTION credentials. The HMAC secret
must be supplied by the PAPER service runtime and kept outside the database.
It is a single-host SQLite reference, not a distributed authorization service.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import hmac
from contextlib import closing
import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Mapping

from .risk_controlled_orders import RiskControlledOrderCoordinator


@dataclass(frozen=True)
class PaperRiskAuthorization:
    authorization_id: str
    token: str
    environment: str
    account_id: str
    order_id: str
    reservation_id: str
    instrument: str
    side: str
    quantity: int
    expires_at: float
    binding_sha256: str


class PaperOrderAdmissionService:
    """Issue, verify, consume and revoke PAPER-only risk authorizations."""

    def __init__(self, coordinator: RiskControlledOrderCoordinator, *, token_secret: bytes,
                 ttl_seconds: int = 60, clock=time.time, risk_manager_authorizer=None,
                 timeout: float = 10.0):
        if not isinstance(coordinator, RiskControlledOrderCoordinator):
            raise ValueError("必须注入可信RiskControlledOrderCoordinator")
        if not isinstance(token_secret, bytes) or len(token_secret) < 32:
            raise ValueError("PAPER授权密钥必须至少32字节，并由运行环境安全注入")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
            raise ValueError("授权有效期必须为正整数")
        self.coordinator = coordinator
        self.database = coordinator.database
        self._secret = bytes(token_secret)
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self.risk_manager_authorizer = risk_manager_authorizer
        self.timeout = timeout
        with closing(self._session()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_risk_authorizations(
                authorization_id TEXT PRIMARY KEY, token_sha256 TEXT NOT NULL UNIQUE,
                environment TEXT NOT NULL CHECK(environment='PAPER'), account_id TEXT NOT NULL,
                order_id TEXT NOT NULL UNIQUE, reservation_id TEXT NOT NULL,
                binding_json TEXT NOT NULL, binding_sha256 TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('ISSUED','CONSUMED','REVOKED','EXPIRED')),
                issued_at REAL NOT NULL, expires_at REAL NOT NULL,
                consumed_at REAL, revoked_at REAL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(order_id) REFERENCES lifecycle_orders(order_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_authorization_events(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, authorization_id TEXT NOT NULL,
                event_type TEXT NOT NULL, reason TEXT NOT NULL, binding_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.executescript("""
                CREATE TRIGGER IF NOT EXISTS paper_authorization_events_no_update BEFORE UPDATE ON paper_authorization_events
                BEGIN SELECT RAISE(ABORT,'paper authorization events are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS paper_authorization_events_no_delete BEFORE DELETE ON paper_authorization_events
                BEGIN SELECT RAISE(ABORT,'paper authorization events are immutable'); END;
            """)
            db.executescript("""
                CREATE TRIGGER IF NOT EXISTS paper_authorizations_immutable_fields
                BEFORE UPDATE ON paper_risk_authorizations
                WHEN OLD.authorization_id != NEW.authorization_id
                  OR OLD.token_sha256 != NEW.token_sha256
                  OR OLD.environment != NEW.environment
                  OR OLD.account_id != NEW.account_id
                  OR OLD.order_id != NEW.order_id
                  OR OLD.reservation_id != NEW.reservation_id
                  OR OLD.binding_json != NEW.binding_json
                  OR OLD.binding_sha256 != NEW.binding_sha256
                  OR OLD.issued_at != NEW.issued_at
                  OR OLD.expires_at != NEW.expires_at
                  OR NOT ((OLD.status='ISSUED' AND NEW.status IN ('CONSUMED','REVOKED','EXPIRED')))
                  OR (NEW.status='CONSUMED' AND (NEW.consumed_at IS NULL OR NEW.revoked_at IS NOT NULL))
                  OR (NEW.status='REVOKED' AND (NEW.revoked_at IS NULL OR NEW.consumed_at IS NOT NULL))
                  OR (NEW.status='EXPIRED' AND (NEW.consumed_at IS NOT NULL OR NEW.revoked_at IS NOT NULL))
                BEGIN SELECT RAISE(ABORT,'paper authorization identity is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS paper_authorizations_no_delete BEFORE DELETE ON paper_risk_authorizations
                BEGIN SELECT RAISE(ABORT,'paper authorizations are immutable'); END;
            """)

    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return db

    @staticmethod
    def _canonical(binding: dict) -> tuple[str, str]:
        raw = json.dumps(binding, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return raw, sha256(raw.encode("utf-8")).hexdigest()

    def _token(self, authorization_id: str, binding_sha256: str) -> str:
        body = f"PAPER:{authorization_id}:{binding_sha256}".encode("utf-8")
        return "paper." + hmac.new(self._secret, body, sha256).hexdigest()

    def _issue_in_transaction(self, db, binding: dict) -> None:
        if binding.get("environment") != "PAPER":
            raise PermissionError("只允许签发PAPER授权")
        now = float(self.clock())
        if not now >= 0 or now != now or now == float("inf"):
            raise RuntimeError("授权签发时钟无效")
        expires = now + self.ttl_seconds
        raw, digest = self._canonical(binding)
        authorization_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"paper:{binding['order_id']}:{digest}"))
        token = self._token(authorization_id, digest)
        token_digest = sha256(token.encode("utf-8")).hexdigest()
        prior = db.execute("SELECT * FROM paper_risk_authorizations WHERE order_id=?", (binding["order_id"],)).fetchone()
        if prior:
            if prior["binding_sha256"] != digest or prior["token_sha256"] != token_digest:
                raise ValueError("纸面订单已绑定不同授权，不允许覆盖")
            return
        db.execute("""INSERT INTO paper_risk_authorizations(
            authorization_id,token_sha256,environment,account_id,order_id,reservation_id,
            binding_json,binding_sha256,status,issued_at,expires_at)
            VALUES(?,?,'PAPER',?,?,?,?,?,'ISSUED',?,?)""",
            (authorization_id, token_digest, binding["account_id"], binding["order_id"],
             binding["reservation_id"], raw, digest, now, expires))
        db.execute("INSERT INTO paper_authorization_events(authorization_id,event_type,reason,binding_sha256) VALUES(?,?,?,?)",
                   (authorization_id, "ISSUED", "可信快照/中央风险/预算预留/纸面订单在同一事务完成", digest))

    def admit(self, *, _approval_binding: Mapping[str, object] | None = None,
              **order_request) -> PaperRiskAuthorization:
        """Create a risk-controlled paper order and its authorization atomically."""
        if _approval_binding is not None and not isinstance(_approval_binding, Mapping):
            raise ValueError("人工审批绑定必须为映射")
        order = self.coordinator.create_order(
            **order_request, _paper_authorization_issuer=self._issue_in_transaction,
            _paper_approval_binding=_approval_binding)
        with closing(self._session()) as db:
            row = db.execute("SELECT * FROM paper_risk_authorizations WHERE order_id=?", (order.order_id,)).fetchone()
        if row is None:
            with closing(self._session()) as db:
                db.execute("CREATE TABLE IF NOT EXISTS risk_control_locks(account_id TEXT PRIMARY KEY,locked INTEGER NOT NULL CHECK(locked IN (0,1)),reason TEXT NOT NULL,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
                db.execute("INSERT INTO risk_control_locks(account_id,locked,reason) VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason,updated_at=CURRENT_TIMESTAMP",
                           (order.account_id, "纸面订单缺少对应PAPER风险授权，禁止新增风险并要求对账"))
                db.commit()
            raise RuntimeError("纸面订单创建成功但授权记录缺失；账户已冻结并要求对账")
        token = self._token(row["authorization_id"], row["binding_sha256"])
        if sha256(token.encode("utf-8")).hexdigest() != row["token_sha256"]:
            raise PermissionError("PAPER授权凭证校验失败")
        binding = json.loads(row["binding_json"])
        return PaperRiskAuthorization(row["authorization_id"], token, row["environment"],
            row["account_id"], row["order_id"], row["reservation_id"], binding["instrument"],
            binding["side"], binding["quantity"], row["expires_at"], row["binding_sha256"])

    def consume(self, token: str, *, order_id: str, account_id: str,
                environment: str = "PAPER") -> dict:
        """Atomically consume a single-use PAPER credential for its exact order."""
        if environment != "PAPER":
            raise PermissionError("PAPER授权不得用于MANUAL_LIVE或PRODUCTION")
        if not isinstance(token, str) or not token.startswith("paper.") or len(token) > 256:
            raise PermissionError("PAPER授权凭证格式无效")
        token_digest = sha256(token.encode("utf-8")).hexdigest()
        db = self._session()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM paper_risk_authorizations WHERE token_sha256=?", (token_digest,)).fetchone()
            if row is None:
                db.rollback(); raise PermissionError("PAPER授权不存在或凭证无效")
            expected_token = self._token(row["authorization_id"], row["binding_sha256"])
            if not hmac.compare_digest(expected_token, token):
                db.rollback(); raise PermissionError("PAPER授权凭证认证失败")
            if row["environment"] != environment or row["order_id"] != order_id or row["account_id"] != account_id:
                db.rollback(); raise PermissionError("PAPER授权账户/订单/环境绑定不匹配")
            lock_tables = {item[0] for item in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('reconciliation_locks','risk_control_locks')"
            )}
            if lock_tables != {"reconciliation_locks", "risk_control_locks"}:
                db.rollback(); raise PermissionError("账户冻结状态表缺失，拒绝消费PAPER授权")
            reconciliation_lock = db.execute(
                "SELECT locked FROM reconciliation_locks WHERE account_id=?", (account_id,)
            ).fetchone()
            risk_lock = db.execute(
                "SELECT locked FROM risk_control_locks WHERE account_id=?", (account_id,)
            ).fetchone()
            if (reconciliation_lock is not None and reconciliation_lock["locked"]) or (
                    risk_lock is not None and risk_lock["locked"]):
                db.rollback(); raise PermissionError("账户已进入对账或风险控制冻结状态，禁止消费PAPER授权")
            if row["status"] != "ISSUED":
                db.rollback(); raise PermissionError("PAPER授权已消费、撤销或过期")
            now = float(self.clock())
            if not now < row["expires_at"]:
                db.execute("UPDATE paper_risk_authorizations SET status='EXPIRED' WHERE authorization_id=?", (row["authorization_id"],))
                db.execute("INSERT INTO paper_authorization_events(authorization_id,event_type,reason,binding_sha256) VALUES(?,?,?,?)",
                           (row["authorization_id"], "EXPIRED", "授权超过有效期；风险预算不自动释放", row["binding_sha256"]))
                db.commit(); raise PermissionError("PAPER授权已过期；预算仍按订单状态管理")
            binding = json.loads(row["binding_json"])
            canonical_json, canonical_digest = self._canonical(binding)
            order = db.execute("SELECT * FROM lifecycle_orders WHERE order_id=?", (order_id,)).fetchone()
            reservation = db.execute("SELECT * FROM reservations WHERE reservation_id=?", (row["reservation_id"],)).fetchone()
            evidence = db.execute("SELECT * FROM controlled_order_evidence WHERE order_id=?", (order_id,)).fetchone()
            if (canonical_json != row["binding_json"] or canonical_digest != row["binding_sha256"]
                    or order is None or reservation is None or evidence is None
                    or order["status"] != "CREATED"
                    or order["account_id"] != account_id or order["reservation_id"] != row["reservation_id"]
                    or order["client_order_id"] != binding["client_order_id"]
                    or order["request_sha256"] != binding["request_sha256"]
                    or order["instrument"] != binding["instrument"] or order["side"] != binding["side"]
                    or order["quantity"] != binding["quantity"]
                    or order["policy_id"] != binding["policy_id"]
                    or order["policy_version"] != binding["policy_version"]
                    or order["policy_sha256"] != binding["policy_sha256"]
                    or reservation["account_id"] != account_id
                    or reservation["asset_type"] != binding["asset_type"]
                    or reservation["strategy_id"] != binding["strategy_id"]
                    or reservation["amount"] != binding["risk_amount"]
                    or reservation["policy_id"] != binding["policy_id"]
                    or reservation["policy_version"] != binding["policy_version"]
                    or reservation["policy_sha256"] != binding["policy_sha256"]
                    or reservation["status"] not in {"OPEN", "PARTIALLY_FILLED"}
                    or evidence["snapshot_sha256"] != binding["snapshot_sha256"]
                    or evidence["revaluation_sha256"] != binding["revaluation_sha256"]
                    or evidence["portfolio_risk_sha256"] != binding["portfolio_risk_sha256"]
                    or evidence["source_id"] != binding["source_id"]
                    or evidence["observed_at"] != binding["observed_at"]):
                db.rollback(); raise PermissionError("PAPER授权与订单/预算/风险证据状态不一致")
            db.execute("UPDATE paper_risk_authorizations SET status='CONSUMED',consumed_at=? WHERE authorization_id=? AND status='ISSUED'",
                       (now, row["authorization_id"]))
            if db.execute("SELECT changes()").fetchone()[0] != 1:
                db.rollback(); raise PermissionError("PAPER授权并发消费冲突")
            db.execute("INSERT INTO paper_authorization_events(authorization_id,event_type,reason,binding_sha256) VALUES(?,?,?,?)",
                       (row["authorization_id"], "CONSUMED", "纸面订单授权一次性消费", row["binding_sha256"]))
            db.commit()
            return binding
        except Exception:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

    def revoke(self, token: str, *, reason: str, risk_manager_credential=None) -> None:
        """Revoke an unused PAPER authorization; never releases its reservation."""
        if self.risk_manager_authorizer is None or not callable(self.risk_manager_authorizer):
            raise PermissionError("未配置独立风险管理撤销授权器")
        try:
            accepted = self.risk_manager_authorizer(risk_manager_credential, token)
        except Exception as exc:
            raise PermissionError("风险管理撤销授权验证异常") from exc
        if accepted is not True:
            raise PermissionError("风险管理撤销授权验证失败")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
            raise ValueError("撤销原因无效")
        token_digest = sha256(token.encode("utf-8")).hexdigest()
        with closing(self._session()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM paper_risk_authorizations WHERE token_sha256=?", (token_digest,)).fetchone()
            if row is None or row["status"] != "ISSUED":
                db.rollback(); raise PermissionError("授权不存在或已进入终态")
            db.execute("UPDATE paper_risk_authorizations SET status='REVOKED',revoked_at=? WHERE authorization_id=?",
                       (float(self.clock()), row["authorization_id"]))
            db.execute("INSERT INTO paper_authorization_events(authorization_id,event_type,reason,binding_sha256) VALUES(?,?,?,?)",
                       (row["authorization_id"], "REVOKED", reason.strip(), row["binding_sha256"]))
            db.commit()

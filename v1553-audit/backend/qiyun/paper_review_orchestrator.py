"""PAPER-only bridge from integrated human review to controlled order admission.

This module does not create an approval authority. The host must inject an
independent verifier backed by authenticated identities and protected signing
keys. Approval nonces are durably consumed before order admission; a crash may
burn an approval, but can never make it replayable. Only PAPER is supported.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import sqlite3
import hashlib
import time
from datetime import datetime, timezone
from typing import Mapping, Protocol
from numbers import Real

from .paper_order_admission import PaperOrderAdmissionService, PaperRiskAuthorization
from .models import AuthorizationStage
from .integration import IntegratedCycle
from .pretrade_gate import PreTradeReview


@dataclass(frozen=True)
class StrategyApproval:
    issuer_id: str
    issuer_role: str
    issued_at: float
    expires_at: float
    nonce: str
    payload: Mapping[str, object]
    signature: str


class StrategyApprovalVerifier(Protocol):
    def verify(self, *, issuer_id: str, issuer_role: str,
               canonical_payload: bytes, signature: str) -> bool:
        """Verify signature and issuer role against an independently governed trust store."""


@dataclass(frozen=True)
class PaperOrchestrationResult:
    authorization: PaperRiskAuthorization
    review_id: str
    approval_digest: str


class PaperReviewOrderOrchestrator:
    """Require a signed, scoped human approval before the existing PAPER gate."""

    def __init__(self, admission: PaperOrderAdmissionService, *,
                 approval_verifier: StrategyApprovalVerifier,
                 clock=time.time, timeout: float = 10.0):
        if not isinstance(admission, PaperOrderAdmissionService):
            raise ValueError("必须注入受控PAPER准入服务")
        if not callable(getattr(approval_verifier, "verify", None)):
            raise ValueError("必须注入独立策略审批签名验证器")
        self.admission = admission
        self.verifier = approval_verifier
        self.clock = clock
        self.timeout = timeout
        with sqlite3.connect(self.admission.database, timeout=timeout) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_strategy_approval_nonces(
                issuer_id TEXT NOT NULL, nonce TEXT NOT NULL,
                approval_sha256 TEXT NOT NULL, consumed_at REAL NOT NULL,
                PRIMARY KEY(issuer_id, nonce))""")
            db.executescript("""
                CREATE TRIGGER IF NOT EXISTS paper_strategy_approval_nonces_no_update
                BEFORE UPDATE ON paper_strategy_approval_nonces
                BEGIN SELECT RAISE(ABORT,'strategy approval nonce records are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS paper_strategy_approval_nonces_no_delete
                BEFORE DELETE ON paper_strategy_approval_nonces
                BEGIN SELECT RAISE(ABORT,'strategy approval nonce records are immutable'); END;
            """)
            db.commit()

    @staticmethod
    def _canonical(payload: Mapping[str, object]) -> bytes:
        return json.dumps(dict(payload), sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")

    @staticmethod
    def _required_review(cycle: IntegratedCycle) -> tuple[str, str]:
        if not isinstance(cycle, IntegratedCycle):
            raise PermissionError("必须使用系统生成的IntegratedCycle对象")
        if getattr(cycle, "stage", None) != AuthorizationStage.PAPER:
            raise PermissionError("统一订单编排器仅接受PAPER阶段的集成审查结果")
        if getattr(cycle, "status", None) != "READY_FOR_HUMAN_REVIEW":
            raise PermissionError("集成审查未达到READY_FOR_HUMAN_REVIEW")
        review = getattr(cycle, "review", None)
        if not isinstance(review, PreTradeReview) or getattr(review, "status", None) != "READY_FOR_HUMAN_REVIEW":
            raise PermissionError("缺少系统生成且通过的预交易人工审查记录")
        if getattr(cycle, "order_created", True) is not False:
            raise PermissionError("研究审查层不得创建订单")
        if getattr(cycle, "broker_authorized", True) is not False:
            raise PermissionError("研究审查层不得授予券商权限")
        from .pretrade_gate import REQUIRED_CHECKS, CheckStatus
        raw_checks = getattr(review, "checks", None)
        if not isinstance(raw_checks, tuple):
            raise PermissionError("预交易审查检查项必须为不可变元组")
        check_names = []
        for item in raw_checks:
            if (not isinstance(item, tuple) or len(item) != 2
                    or not isinstance(item[0], str) or not isinstance(item[1], str)):
                raise PermissionError("预交易审查检查项结构无效")
            check_names.append(item[0])
        if (len(check_names) != len(set(check_names))
                or set(check_names) != set(REQUIRED_CHECKS)):
            raise PermissionError("预交易审查检查项存在重复、缺失或未定义名称")
        checks = dict(raw_checks)
        for name in REQUIRED_CHECKS:
            status = checks.get(name)
            if status == CheckStatus.PASS.value:
                continue
            if name in {"central_risk_budget", "exposure_ledgers"} and status == CheckStatus.DEFERRED.value:
                continue
            raise PermissionError("预交易审查必需检查项未通过或未获允许的PAPER延后核验：" + name)
        blockers = tuple(getattr(review, "blockers", ()))
        if blockers or tuple(getattr(cycle, "blockers", ())):
            raise PermissionError("集成审查仍存在阻断项")
        review_id = getattr(review, "review_id", None)
        if not isinstance(review_id, str) or len(review_id) != 64:
            raise PermissionError("预交易审查标识无效")
        if (not isinstance(review.order_intent, Mapping)
                or not isinstance(review.checks, tuple)
                or not isinstance(review.created_at, datetime)
                or review.created_at.tzinfo is None
                or review.created_at.utcoffset() is None):
            raise PermissionError("预交易审查内容或时间戳结构无效")
        canonical = {
            "intent": {str(key): repr(value) for key, value in review.order_intent.items()},
            "checks": [(name, status) for name, status in review.checks],
            "created_at": review.created_at.astimezone(timezone.utc).isoformat(),
        }
        expected_review_id = hashlib.sha256(json.dumps(
            canonical, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
        if expected_review_id != review_id:
            raise PermissionError("预交易审查内容与其摘要不一致")
        return review_id, str(getattr(cycle, "risk_policy_sha256", "") or "")

    def admit(self, *, cycle, approval: StrategyApproval, order_request: Mapping[str, object],
              environment: str = "PAPER") -> PaperOrchestrationResult:
        if environment != "PAPER":
            raise PermissionError("统一编排器仅允许PAPER；MANUAL_LIVE/PRODUCTION永久拒绝")
        review_id, policy_hash = self._required_review(cycle)
        if len(policy_hash) != 64:
            raise PermissionError("集成审查缺少有效的中央风险政策SHA-256身份")
        try:
            int(policy_hash, 16)
        except ValueError as exc:
            raise PermissionError("中央风险政策身份不是SHA-256") from exc
        if not isinstance(approval, StrategyApproval):
            raise PermissionError("缺少可信策略人工审批记录")
        if (not isinstance(approval.issuer_id, str) or not approval.issuer_id.strip()
                or len(approval.issuer_id) > 256
                or not isinstance(approval.issuer_role, str)
                or not isinstance(approval.nonce, str) or not approval.nonce.strip()
                or len(approval.nonce) > 256
                or not isinstance(approval.signature, str) or not approval.signature
                or len(approval.signature) > 8192
                or not isinstance(approval.payload, Mapping)):
            raise PermissionError("审批身份、nonce、签名或载荷格式无效")
        if (isinstance(approval.issued_at, bool) or not isinstance(approval.issued_at, Real)
                or isinstance(approval.expires_at, bool) or not isinstance(approval.expires_at, Real)):
            raise PermissionError("审批时间戳类型无效")
        now = float(self.clock())
        if not math.isfinite(now) or not math.isfinite(approval.issued_at) or not math.isfinite(approval.expires_at):
            raise PermissionError("审批时间戳无效")
        if approval.issued_at > now + 5 or approval.expires_at <= now or approval.expires_at <= approval.issued_at:
            raise PermissionError("策略审批尚未生效或已过期")
        if approval.issuer_role != "STRATEGY_APPROVER":
            raise PermissionError("审批人身份或角色无效")

        req = dict(order_request)
        strategy_version = req.get("strategy_version")
        strategy_artifact_sha256 = req.get("strategy_artifact_sha256")
        if (not isinstance(strategy_version, str) or not strategy_version.strip()
                or len(strategy_version) > 128
                or not isinstance(strategy_artifact_sha256, str)
                or len(strategy_artifact_sha256) != 64):
            raise PermissionError("审批必须绑定明确的策略版本与制品SHA-256")
        try:
            int(strategy_artifact_sha256, 16)
        except ValueError as exc:
            raise PermissionError("策略制品身份不是SHA-256") from exc
        intent = getattr(getattr(cycle, "review", None), "order_intent", None)
        if not isinstance(intent, Mapping):
            raise PermissionError("人工审查缺少可绑定的交易意图")
        expected_intent = {
            "code": req.get("instrument"),
            "side": str(req.get("side", "")).lower(),
            "shares": req.get("quantity"),
            "limit_price": req.get("price"),
        }
        for key, value in expected_intent.items():
            actual = intent.get(key)
            if key == "limit_price":
                try:
                    matches = float(actual) == float(value)
                except (TypeError, ValueError, OverflowError):
                    matches = False
            else:
                matches = actual == value
            if not matches:
                raise PermissionError("订单请求与人工审查意图不一致：" + key)
        binding = {
            "environment": "PAPER",
            "review_id": review_id,
            "risk_policy_sha256": policy_hash,
            "account_id": req.get("account_id"),
            "strategy_id": req.get("strategy_id"),
            "strategy_version": strategy_version,
            "strategy_artifact_sha256": strategy_artifact_sha256,
            "reservation_idempotency_key": req.get("reservation_idempotency_key"),
            "client_order_id": req.get("client_order_id"),
            "asset_type": req.get("asset_type"),
            "instrument": req.get("instrument"),
            "side": req.get("side"),
            "quantity": req.get("quantity"),
            "price": str(req.get("price")),
            "stop_price": str(req.get("stop_price")),
            "snapshot_sha256": getattr(req.get("snapshot"), "content_sha256", None),
            "issuer_id": approval.issuer_id,
            "issuer_role": approval.issuer_role,
            "issued_at": approval.issued_at,
            "expires_at": approval.expires_at,
            "nonce": approval.nonce,
        }
        payload_bytes = self._canonical(dict(approval.payload))
        expected_bytes = self._canonical(binding)
        if payload_bytes != expected_bytes:
            raise PermissionError("人工审批签名载荷与审查/账户/策略/订单/风险政策不一致")
        digest = sha256(payload_bytes).hexdigest()
        try:
            verified = self.verifier.verify(
                issuer_id=approval.issuer_id, issuer_role=approval.issuer_role,
                canonical_payload=payload_bytes, signature=approval.signature)
        except Exception as exc:
            raise PermissionError("人工审批签名验证异常") from exc
        if verified is not True:
            raise PermissionError("人工审批签名或审批人授权验证失败")

        # Burn the approval nonce durably before entering the existing atomic
        # risk/order admission. A crash between these steps fails closed.
        db = sqlite3.connect(self.admission.database, timeout=self.timeout,
                             isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""INSERT INTO paper_strategy_approval_nonces
                (issuer_id, nonce, approval_sha256, consumed_at) VALUES(?,?,?,?)""",
                (approval.issuer_id, approval.nonce, digest, now))
            db.commit()
        except sqlite3.IntegrityError as exc:
            if db.in_transaction:
                db.rollback()
            raise PermissionError("人工审批nonce已使用，拒绝重放") from exc
        except Exception:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()

        admission_request = dict(req)
        admission_request.pop("strategy_version")
        admission_request.pop("strategy_artifact_sha256")
        approval_binding = {
            "review_id": review_id,
            "approval_digest": digest,
            "approval_signature_sha256": sha256(approval.signature.encode("utf-8")).hexdigest(),
            "issuer_id": approval.issuer_id,
            "issuer_role": approval.issuer_role,
            "strategy_version": strategy_version,
            "strategy_artifact_sha256": strategy_artifact_sha256,
            "issued_at": approval.issued_at,
            "expires_at": approval.expires_at,
            "nonce": approval.nonce,
        }
        authorization = self.admission.admit(
            _approval_binding=approval_binding, **admission_request)
        return PaperOrchestrationResult(authorization, review_id, digest)

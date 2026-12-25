"""Versioned, fail-closed risk policy loading and approval validation.

This module validates policy documents. It does not grant broker permissions,
create orders, or turn a research/paper policy into a live trading approval.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import hashlib
from pathlib import Path
from typing import Callable, Mapping
from types import MappingProxyType

from .models import AuthorizationStage, RiskConfig

_REQUIRED_PARAMETERS = {
    "risk_per_trade", "max_single_name", "max_total_exposure",
    "max_stop_distance", "max_daily_loss", "max_drawdown", "lot_size",
}
_APPROVAL_STATES = {"approved", "pending", "unapproved"}
_ALLOWED_POLICY_STATES = {"draft", "pending_approval", "approved", "retired"}


@dataclass(frozen=True)
class RiskPolicySnapshot:
    policy_id: str
    version: str
    status: str
    config: RiskConfig
    effective_from: datetime | None
    approved_by: str | None
    approved_at: datetime | None
    parameter_status: Mapping[str, str]
    content_sha256: str
    approval_verified: bool = False
    approval_reference: str | None = None

    @property
    def unapproved_parameters(self) -> tuple[str, ...]:
        return tuple(sorted(k for k, v in self.parameter_status.items() if v != "approved"))

    @property
    def fully_approved(self) -> bool:
        return (self.status == "approved" and not self.unapproved_parameters
                and self.approved_by is not None and self.approved_at is not None
                and self.effective_from is not None)

    @property
    def live_approved(self) -> bool:
        return self.fully_approved and self.approval_verified


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON包含重复字段：{key}")
        result[key] = value
    return result


def _parse_timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}必须是带时区的ISO-8601时间")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field}不是有效的ISO-8601时间") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field}必须包含时区")
    return parsed.astimezone(timezone.utc)


def load_risk_policy(path: str | Path, *, stage: AuthorizationStage,
                     now: datetime | None = None,
                     approval_verifier: Callable[[RiskPolicySnapshot], object] | None = None) -> RiskPolicySnapshot:
    """Load and validate a policy for analysis/paper; live stages fail closed.

    Draft policies are intentionally usable only for ANALYSIS/PAPER research.
    MANUAL_LIVE additionally requires an external cryptographic/identity verifier;
    JSON approval labels and timestamps alone are not an authenticated approval.
    GUARDED_AUTO remains disabled in this release.
    """
    if not isinstance(stage, AuthorizationStage):
        raise ValueError("授权阶段必须使用AuthorizationStage枚举")
    try:
        raw_bytes = Path(path).read_bytes()
        raw = json.loads(raw_bytes.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"风险政策文件不可读取或格式错误：{exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("风险政策根节点必须是对象")
    allowed_root = {"schema_version", "policy_id", "version", "status",
                    "effective_from", "approval", "parameters", "notes"}
    if set(raw) - allowed_root:
        raise ValueError("风险政策包含未知顶层字段")
    if raw.get("schema_version") != 1:
        raise ValueError("风险政策schema_version缺失或不受支持")
    policy_id, version, status = raw.get("policy_id"), raw.get("version"), raw.get("status")
    if not isinstance(policy_id, str) or not policy_id.strip():
        raise ValueError("policy_id不能为空")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("风险政策version不能为空")
    if not isinstance(status, str) or status not in _ALLOWED_POLICY_STATES:
        raise ValueError("风险政策状态无效")

    params = raw.get("parameters")
    if not isinstance(params, dict) or set(params) != _REQUIRED_PARAMETERS:
        raise ValueError("风险政策参数必须完整且不得包含未知字段")
    values: dict[str, object] = {}
    states: dict[str, str] = {}
    for name, item in params.items():
        if not isinstance(item, dict) or set(item) != {"value", "approval_status"}:
            raise ValueError(f"参数{name}必须包含value和approval_status")
        state = item["approval_status"]
        if not isinstance(state, str) or state not in _APPROVAL_STATES:
            raise ValueError(f"参数{name}审批状态无效")
        values[name] = item["value"]
        states[name] = state
    try:
        config = RiskConfig(**values)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"风险政策参数校验失败：{exc}") from exc

    approval = raw.get("approval")
    if approval is None:
        approval = {}
    if not isinstance(approval, dict):
        raise ValueError("approval必须是对象")
    if set(approval) - {"approved_by", "approved_at", "approval_reference"}:
        raise ValueError("approval包含未知字段")
    approved_by = approval.get("approved_by")
    approved_at = (_parse_timestamp(approval["approved_at"], "approval.approved_at")
                   if approval.get("approved_at") is not None else None)
    effective_from = (_parse_timestamp(raw["effective_from"], "effective_from")
                      if raw.get("effective_from") is not None else None)

    if stage == AuthorizationStage.GUARDED_AUTO:
        raise ValueError("GUARDED_AUTO在当前版本未开放，风险政策文件不得授予自动交易权限")

    if status == "approved":
        if not isinstance(approved_by, str) or not approved_by.strip():
            raise ValueError("已批准政策必须记录approved_by")
        if approved_at is None or effective_from is None:
            raise ValueError("已批准政策必须记录审批时间和生效时间")
        current = now or datetime.now(timezone.utc)
        if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("now必须是带时区的时间")
        current = current.astimezone(timezone.utc)
        if approved_at > current:
            raise ValueError("风险政策审批时间不得晚于当前时间")
        if approved_at > effective_from:
            raise ValueError("风险政策审批时间不得晚于生效时间")
        if any(state != "approved" for state in states.values()):
            raise ValueError("仍有未批准参数，整份政策不得标记为approved")
        if effective_from > current:
            raise ValueError("风险政策尚未到生效时间")
    elif stage == AuthorizationStage.MANUAL_LIVE:
        raise ValueError("未正式批准的风险政策不得用于任何实盘阶段")

    if status == "retired":
        raise ValueError("已废止风险政策不可加载")
    if status in {"draft", "pending_approval"} and stage not in {
        AuthorizationStage.ANALYSIS, AuthorizationStage.PAPER
    }:
        raise ValueError("草案/待审批风险政策仅允许分析或模拟阶段")

    snapshot = RiskPolicySnapshot(
        policy_id=policy_id, version=version, status=status, config=config,
        effective_from=effective_from, approved_by=approved_by,
        approved_at=approved_at, parameter_status=MappingProxyType(dict(states)),
        content_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        approval_reference=approval.get("approval_reference"),
    )
    if stage == AuthorizationStage.MANUAL_LIVE:
        if not snapshot.fully_approved:
            raise ValueError("MANUAL_LIVE必须使用完整批准且已生效的风险政策")
        if not isinstance(snapshot.approval_reference, str) or not snapshot.approval_reference.strip():
            raise ValueError("MANUAL_LIVE风险政策缺少外部审批证据引用")
        if approval_verifier is None or not callable(approval_verifier):
            raise ValueError("MANUAL_LIVE必须注入外部可信审批签名与身份验证器")
        try:
            verified = approval_verifier(snapshot)
        except Exception as exc:
            raise ValueError("风险政策外部审批验证器执行失败") from exc
        if verified is not True:
            raise ValueError("风险政策外部审批签名或审批人身份验证失败")
        from dataclasses import replace
        snapshot = replace(snapshot, approval_verified=True)
    return snapshot


def load_runtime_policy(path: str | Path, *, stage: AuthorizationStage,
                       now: datetime | None = None,
                       approval_verifier: Callable[[RiskPolicySnapshot], object] | None = None) -> RiskPolicySnapshot:
    """Single supported application entry point for a versioned risk policy.

    Call once during process startup and inject the returned immutable snapshot
    into every risk-consuming service. This helper deliberately has no defaults.
    """
    return load_risk_policy(path, stage=stage, now=now, approval_verifier=approval_verifier)

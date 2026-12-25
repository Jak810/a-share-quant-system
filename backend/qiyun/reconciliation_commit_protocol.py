"""Non-executable atomic recovery transaction manifest.

This module specifies the intended single-transaction write set and preconditions.
It deliberately has no database handle, SQL statements, nonce-consumption adapter,
or account-unlock API. A proposal is not authority to recover a fill.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any
from types import MappingProxyType

from .reconciliation_importer import ReconciliationOnlyImporter
from .reconciliation_recovery_plan import RecoveryPlan


_REQUIRED_WRITE_SET = (
    "accounting_fills",
    "accounting_events",
    "accounting_lots",
    "accounting_accounts",
    "lifecycle_fills",
    "lifecycle_orders",
    "lifecycle_events",
    "fills",
    "reservations",
    "budget_limits",
    "budget_events",
    "unified_fill_commits",
    "execution_report_quarantine_resolutions",
    "recovery_commit_receipts",
    "reconciliation_consumed_nonces",
)

_REQUIRED_INVARIANTS = (
    "BEGIN IMMEDIATE and one database transaction for every ledger write",
    "compare the complete pre-commit ledger fingerprint inside that transaction",
    "revalidate broker evidence, snapshot receipt, authorization and stream epoch at commit time",
    "consume the scope-bound dual-approval nonce in the same transaction as all ledger writes",
    "enforce unique fill, quarantine-resolution, idempotency and recovery-receipt keys",
    "replay of the identical recovery key returns the original receipt without a second booking",
    "any mismatch or exception rolls back every ledger write and nonce consumption",
    "retain the account reconciliation lock after posting; unlock requires a separate independent full-account review",
    "never release UNKNOWN or unrelated reservations",
)

_HEX_256 = re.compile(r"^[0-9a-f]{64}$")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _plain(value: Any) -> Any:
    """Convert the preview to canonical JSON-compatible containers."""
    if hasattr(value, "items"):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("recovery preview mapping keys must be strings")
            result[key] = _plain(item)
        return result
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    raise TypeError("recovery preview contains a non-canonical value")


def _freeze(value: Any) -> Any:
    """Recursively freeze the published preview after its digest is calculated."""
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


@dataclass(frozen=True)
class RecoveryCommitProposal:
    """Immutable manifest for review; it is never an executable command."""

    proposal_digest: str
    plan_digest: str
    account_id: str
    order_id: str
    fill_id: str
    evidence_digest: str
    ledger_fingerprint: str
    authorization_scope_digest: str
    authorization_nonce_state: str
    write_set: tuple[str, ...]
    invariants: tuple[str, ...]
    preview: object
    blockers: tuple[str, ...]
    commit_enabled: bool = False

    def reject_commit_attempt(self) -> None:
        """There is intentionally no commit path in this reference package."""
        raise PermissionError(
            "恢复提交协调器尚未具备生产信任根、HA fencing及独立全账户验收；"
            "该对象仅为不可执行事务清单，拒绝任何账本写入"
        )


def build_recovery_commit_proposal(plan: RecoveryPlan) -> RecoveryCommitProposal:
    """Derive a deterministic, fail-closed transaction manifest from a read-only plan."""
    if not isinstance(plan, RecoveryPlan):
        raise TypeError("plan必须为RecoveryPlan")
    for field in ("plan_digest", "evidence_digest", "ledger_fingerprint",
                  "authorization_scope_digest"):
        value = getattr(plan, field)
        if not isinstance(value, str) or not _HEX_256.fullmatch(value):
            raise ValueError("恢复计划摘要字段无效:" + field)
    for field in ("account_id", "order_id", "fill_id"):
        value = getattr(plan, field)
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError("恢复计划标识无效:" + field)
    if plan.executable is not False:
        raise PermissionError("只接受明确标记为不可执行的只读恢复计划")
    if not isinstance(plan.blockers, tuple) or any(
            not isinstance(item, str) or not item for item in plan.blockers):
        raise ValueError("恢复计划阻断项格式无效")

    blockers = tuple(sorted(set(
        plan.blockers + ReconciliationOnlyImporter.REQUIRED_PRODUCTION_CONTROLS
    )))
    preview = _plain(plan.ledger_impact_preview)
    material = {
        "plan_digest": plan.plan_digest,
        "account_id": plan.account_id,
        "order_id": plan.order_id,
        "fill_id": plan.fill_id,
        "evidence_digest": plan.evidence_digest,
        "ledger_fingerprint": plan.ledger_fingerprint,
        "authorization_scope_digest": plan.authorization_scope_digest,
        "authorization_nonce_state": plan.authorization_nonce_state,
        "write_set": list(_REQUIRED_WRITE_SET),
        "invariants": list(_REQUIRED_INVARIANTS),
        "preview": preview,
        "blockers": list(blockers),
        "commit_enabled": False,
    }
    digest = sha256(_canonical(material)).hexdigest()
    return RecoveryCommitProposal(
        proposal_digest=digest,
        plan_digest=plan.plan_digest,
        account_id=plan.account_id,
        order_id=plan.order_id,
        fill_id=plan.fill_id,
        evidence_digest=plan.evidence_digest,
        ledger_fingerprint=plan.ledger_fingerprint,
        authorization_scope_digest=plan.authorization_scope_digest,
        authorization_nonce_state=plan.authorization_nonce_state,
        write_set=_REQUIRED_WRITE_SET,
        invariants=_REQUIRED_INVARIANTS,
        preview=_freeze(preview),
        blockers=blockers,
        commit_enabled=False,
    )

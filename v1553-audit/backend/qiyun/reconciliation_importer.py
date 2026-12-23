"""Fail-closed interface scaffold for reconciliation-only fill import.

This module is intentionally non-operational. It does not parse broker payloads,
write ledgers, release reservations, or resolve UNKNOWN orders. Production
activation requires independently governed broker trust roots, signed and
scope-bound dual-control authorization, immutable evidence storage, stream/epoch
fencing, and an atomic multi-ledger transaction coordinator. None are supplied
here. This is not a production recovery mechanism.

The envelope checks below are structural validation only. Separate trust-boundary
contracts and single-host SQLite reference adapters now exist for signature
verification, source/account identity lookup, immutable-content archival and
durable nonce consumption. They are not production trust roots, WORM storage or
multi-host fencing, and this disabled importer does not invoke them to write a
ledger or unlock an account.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


def _required_text(value: object, field: str, *, max_length: int = 256) -> None:
    if (not isinstance(value, str) or not value or not value.strip()
            or len(value) > max_length or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(
            f"{field}必须为无首尾空白、无控制字符的非空字符串且长度不超过{max_length}"
        )


def _parse_aware(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field}必须为带时区的ISO-8601时间")
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{field}必须为带时区的ISO-8601时间") from None
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(f"{field}必须为带时区的ISO-8601时间")
    return instant.astimezone(timezone.utc)


@dataclass(frozen=True)
class ReconciliationImportScope:
    environment: str
    broker_source_id: str
    account_id: str
    order_id: str
    evidence_digest: str
    stream_namespace: str
    stream_id: str
    stream_epoch: str

    def __post_init__(self) -> None:
        for field in ("environment", "broker_source_id", "account_id", "order_id",
                      "stream_namespace", "stream_id", "stream_epoch"):
            _required_text(getattr(self, field), field)
        if (not isinstance(self.evidence_digest, str)
                or len(self.evidence_digest) != 64
                or any(c not in "0123456789abcdef" for c in self.evidence_digest)):
            raise ValueError("evidence_digest必须为64位小写SHA-256十六进制摘要")
        if (not self.stream_epoch.isascii() or not self.stream_epoch.isdecimal()
                or str(int(self.stream_epoch)) != self.stream_epoch):
            raise ValueError("stream_epoch必须为规范的非负十进制整数文本")


@dataclass(frozen=True)
class ReconciliationAuthorizationEnvelope:
    """Typed envelope; its presence is never proof of authorization."""

    environment: str
    broker_source_id: str
    account_id: str
    order_id: str
    evidence_digest: str
    operation: str
    quantity_limit: int
    stream_namespace: str
    stream_id: str
    stream_epoch: int
    not_before: str
    expires_at: str
    nonce: str
    approver_ids: tuple[str, ...]
    signature: bytes
    # Optional at the shared contract layer; read-only recovery planning requires
    # it to bind approvals to the exact evidence/snapshot/ledger preview digest.
    recovery_plan_digest: str | None = None

    def __post_init__(self) -> None:
        for field in ("environment", "broker_source_id", "account_id", "order_id",
                      "stream_namespace", "stream_id", "nonce"):
            _required_text(getattr(self, field), field)
        if (not isinstance(self.evidence_digest, str)
                or len(self.evidence_digest) != 64
                or any(c not in "0123456789abcdef" for c in self.evidence_digest)):
            raise ValueError("evidence_digest必须为64位小写SHA-256十六进制摘要")
        if self.operation != "IMPORT_VERIFIED_MISSING_FILL":
            raise ValueError("授权operation不在允许范围")
        if (isinstance(self.quantity_limit, bool)
                or not isinstance(self.quantity_limit, int) or self.quantity_limit <= 0):
            raise ValueError("quantity_limit必须为正整数")
        if (isinstance(self.stream_epoch, bool)
                or not isinstance(self.stream_epoch, int) or self.stream_epoch < 0):
            raise ValueError("stream_epoch必须为非负整数")
        start = _parse_aware(self.not_before, "not_before")
        end = _parse_aware(self.expires_at, "expires_at")
        if end <= start:
            raise ValueError("expires_at必须晚于not_before")
        if (not isinstance(self.approver_ids, tuple) or len(self.approver_ids) < 2
                or any(
                    not isinstance(x, str) or not x or not x.strip()
                    or x != x.strip() or len(x) > 256
                    or any(ord(char) < 32 or ord(char) == 127 for char in x)
                    for x in self.approver_ids
                )
                or len(set(self.approver_ids)) != len(self.approver_ids)):
            raise ValueError(
                "approver_ids必须是至少两个互不相同且规范化的身份标识"
            )
        if not isinstance(self.signature, bytes) or not 1 <= len(self.signature) <= 8192:
            raise ValueError("signature必须为1至8192字节")
        if self.recovery_plan_digest is not None and (
                not isinstance(self.recovery_plan_digest, str)
                or len(self.recovery_plan_digest) != 64
                or any(char not in "0123456789abcdef" for char in self.recovery_plan_digest)):
            raise ValueError("recovery_plan_digest必须为64位小写SHA-256摘要")

    def validate_scope(self, scope: ReconciliationImportScope, *,
                       requested_quantity: int, now: datetime) -> None:
        """Check exact envelope binding and time window; this is NOT authorization."""
        if not isinstance(scope, ReconciliationImportScope):
            raise TypeError("scope必须为ReconciliationImportScope")
        if (isinstance(requested_quantity, bool) or not isinstance(requested_quantity, int)
                or requested_quantity <= 0):
            raise ValueError("requested_quantity必须为正整数")
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now必须为带时区的datetime")
        fields = (
            ("environment", scope.environment),
            ("broker_source_id", scope.broker_source_id),
            ("account_id", scope.account_id),
            ("order_id", scope.order_id),
            ("evidence_digest", scope.evidence_digest),
            ("stream_namespace", scope.stream_namespace),
            ("stream_id", scope.stream_id),
            ("stream_epoch", scope.stream_epoch),
        )
        for field, actual in fields:
            expected = str(self.stream_epoch) if field == "stream_epoch" else getattr(self, field)
            if actual != expected:
                raise PermissionError(f"授权范围与请求不匹配:{field}")
        if requested_quantity > self.quantity_limit:
            raise PermissionError("请求数量超过授权上限")
        instant = now.astimezone(timezone.utc)
        if instant < _parse_aware(self.not_before, "not_before"):
            raise PermissionError("授权尚未生效")
        if instant >= _parse_aware(self.expires_at, "expires_at"):
            raise PermissionError("授权已过期")


class ReconciliationOnlyImporter:
    """Non-operational API boundary; always fails closed in V1.55.3."""

    FEATURE_NAME = "reconciliation_only_importer"

    REQUIRED_PRODUCTION_CONTROLS = (
        "broker-native signature and identity verification",
        "independent account-bound broker source identity registry",
        "KMS/HSM-backed signed authorization bound to environment/account/order/evidence digest",
        "independent dual-control approver identities",
        "authenticated approver identity provider and distinct human principals",
        "one-time authorization nonce consumption",
        "durable nonce persistence and revocation checks",
        "immutable evidence archive",
        "WORM raw-evidence storage with retention and legal-hold controls",
        "broker stream namespace/id/epoch fencing",
        "broker-authoritative epoch reset and recovery protocol",
        "atomic order/fill/cash/positions/lots/fees/reservation/all-budget-tier transaction",
        "multi-host serialization and crash recovery",
        "production database HA, fencing and failover acceptance",
        "independent full-account reconciliation before separate dual-control unlock",
    )

    def __init__(self, *, feature_enabled: bool = False) -> None:
        if not isinstance(feature_enabled, bool):
            raise TypeError("feature_enabled必须为bool")
        # There is deliberately no runtime override, environment variable, or
        # caller-supplied dependency injection that can activate this scaffold.
        if feature_enabled:
            raise PermissionError(
                "补账导入器尚未完成生产信任根、双人授权及原子事务实现，禁止启用"
            )
        self.feature_enabled = False

    @property
    def readiness(self) -> dict[str, object]:
        return {
            "operational": False,
            "feature_enabled": False,
            "missing_controls": self.REQUIRED_PRODUCTION_CONTROLS,
        }

    def import_missing_fill(self, *, scope: ReconciliationImportScope,
                            authorization_envelope: object,
                            broker_execution_evidence: object) -> None:
        """Reject every attempted write until a separately reviewed implementation exists."""
        del scope, authorization_envelope, broker_execution_evidence
        raise PermissionError(
            "reconciliation-only补账功能当前仅有接口骨架；"
            "未实现独立证据认证、授权验证及原子账本协调，拒绝任何写入"
        )

    def release_reconciliation_lock(self, *, account_id: str,
                                    authorization_envelope: object) -> None:
        """The importer is never an authority for unlocking an account."""
        del account_id, authorization_envelope
        raise PermissionError(
            "补账导入器无权解除对账锁；必须独立完成全账户对账及双人解锁"
        )

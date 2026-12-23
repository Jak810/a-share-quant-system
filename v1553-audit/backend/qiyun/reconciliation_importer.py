"""Fail-closed interface scaffold for reconciliation-only fill import.

This module is intentionally non-operational. It does not parse broker payloads,
write ledgers, release reservations, or resolve UNKNOWN orders. Production
activation requires independently governed trust roots and an atomic
reconciliation transaction coordinator, none of which are supplied here.
"""
from __future__ import annotations

from dataclasses import dataclass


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


class ReconciliationOnlyImporter:
    """Non-operational API boundary; always fails closed in V1.55.3."""

    FEATURE_NAME = "reconciliation_only_importer"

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

    def import_missing_fill(self, *, scope: ReconciliationImportScope,
                            authorization_envelope: object,
                            broker_execution_evidence: object) -> None:
        """Reject every attempted write until the governed implementation exists."""
        del scope, authorization_envelope, broker_execution_evidence
        raise PermissionError(
            "reconciliation-only补账功能当前仅有接口骨架；"
            "未实现独立证据认证、授权验证及原子账本协调，拒绝任何写入"
        )

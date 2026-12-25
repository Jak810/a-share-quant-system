"""Signed, point-in-time dataset provenance evidence.

Verification is delegated to an independently configured trust store. This module
never treats caller-provided booleans as proof and does not certify provider
completeness or the contents of the source system.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Callable


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 512:
        raise ValueError(f"{field}必须为规范化非空字符串")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{field}包含控制字符")
    return value


def _hash(value: object, field: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{field}必须为64位小写SHA-256")
    return value


def _utc(value: object, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field}必须为带时区时间")
    return value.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class SignedDatasetManifest:
    provider_id: str
    dataset_id: str
    snapshot_id: str
    dataset_sha256: str
    schema_sha256: str
    retrieved_at: datetime
    available_through: datetime
    signer_key_id: str
    signature: str

    def __post_init__(self) -> None:
        for field in ("provider_id", "dataset_id", "snapshot_id", "signer_key_id", "signature"):
            _text(getattr(self, field), field)
        _hash(self.dataset_sha256, "dataset_sha256")
        _hash(self.schema_sha256, "schema_sha256")
        retrieved, available = _utc(self.retrieved_at, "retrieved_at"), _utc(self.available_through, "available_through")
        if available > retrieved:
            raise ValueError("available_through不得晚于retrieved_at")

    def signed_payload(self) -> bytes:
        record = {
            "provider_id": self.provider_id,
            "dataset_id": self.dataset_id,
            "snapshot_id": self.snapshot_id,
            "dataset_sha256": self.dataset_sha256,
            "schema_sha256": self.schema_sha256,
            "retrieved_at": _utc(self.retrieved_at, "retrieved_at"),
            "available_through": _utc(self.available_through, "available_through"),
            "signer_key_id": self.signer_key_id,
        }
        return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    @property
    def manifest_sha256(self) -> str:
        return hashlib.sha256(self.signed_payload()).hexdigest()

    def verify(self, verifier: Callable[[str, bytes, str], bool], *,
               expected_dataset_sha256: str, as_of: datetime,
               allowed_providers: frozenset[str]) -> bool:
        if not callable(verifier):
            raise ValueError("必须提供独立签名验证器")
        _hash(expected_dataset_sha256, "expected_dataset_sha256")
        _utc(as_of, "as_of")
        if not isinstance(allowed_providers, frozenset) or not allowed_providers:
            raise ValueError("allowed_providers必须为非空frozenset")
        if self.provider_id not in allowed_providers:
            return False
        if self.dataset_sha256 != expected_dataset_sha256:
            return False
        if self.available_through > as_of:
            return False
        try:
            return verifier(self.signer_key_id, self.signed_payload(), self.signature) is True
        except Exception:
            return False

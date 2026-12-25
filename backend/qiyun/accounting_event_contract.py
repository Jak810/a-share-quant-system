"""Immutable PAPER accounting-event contracts; no ledger writer or posting authority."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Callable


_EVENT_TYPES = {
    "CASH_DEPOSIT", "CASH_WITHDRAWAL", "CASH_DIVIDEND",
    "SPLIT", "REVERSE_SPLIT", "BONUS_SHARES",
}
_MAX_SOURCE_BYTES = 1_000_000
_MAX_TERMS_BYTES = 65_536
_MAX_DECIMAL_DIGITS = 128
_MAX_DECIMAL_EXPONENT = 128
_MAX_INTEGER = 2**63 - 1


def _identifier(value: object, name: str, limit: int = 128) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name} must be a canonical non-empty identifier")
    return value


def _timestamp(value: object, name: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError(f"{name} must be a finite Decimal")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{name} must be a finite Decimal") from None
    if not result.is_finite():
        raise ValueError(f"{name} must be a finite Decimal")
    parts = result.as_tuple()
    if (len(parts.digits) > _MAX_DECIMAL_DIGITS
            or abs(parts.exponent) > _MAX_DECIMAL_EXPONENT
            or (result != 0 and abs(result.adjusted()) > _MAX_DECIMAL_EXPONENT)):
        raise ValueError(f"{name} exceeds supported Decimal precision")
    return result


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= _MAX_INTEGER:
        raise ValueError(f"{name} must be a positive bounded integer")
    return value


def _freeze_json(value: object, depth: int = 0):
    if depth > 12:
        raise ValueError("terms nesting exceeds limit")
    if value is None or type(value) is bool:
        return value
    if isinstance(value, str):
        if len(value) > 4096 or any(ord(c) < 32 and c not in "\t\n\r" for c in value):
            raise ValueError("terms contain invalid text")
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        if abs(value) > _MAX_INTEGER:
            raise ValueError("terms integer exceeds limit")
        return value
    if isinstance(value, float):
        raise ValueError("terms must not contain binary floating-point values")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("terms Decimal must be finite")
        return str(_decimal(value, "terms Decimal"))
    if isinstance(value, Mapping):
        frozen = {}
        for key, item in value.items():
            _identifier(key, "terms key", 128)
            frozen[key] = _freeze_json(item, depth + 1)
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json(item, depth + 1) for item in value)
    raise ValueError("terms must contain only canonical JSON-compatible values")


def _thaw_json(value: object):
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


@dataclass(frozen=True)
class AccountingEventEnvelope:
    event_id: str
    account_id: str
    event_type: str
    source_namespace: str
    source_event_id: str
    currency: str
    effective_at: datetime
    created_at: datetime
    source_payload: bytes
    cash_delta: Decimal = Decimal("0")
    instrument: str | None = None
    quantity_delta: int = 0
    source_sequence: int | None = None
    source_signer_key_id: str | None = None
    source_signature: bytes | None = None
    terms: Mapping = field(default_factory=dict)
    source_payload_sha256: str = field(init=False)
    canonical_payload_sha256: str = field(init=False)
    idempotency_key: str = field(init=False)
    _terms_json: str = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        for name in ("event_id", "account_id", "source_namespace", "source_event_id"):
            _identifier(getattr(self, name), name)
        if not isinstance(self.event_type, str) or self.event_type not in _EVENT_TYPES:
            raise ValueError("unsupported accounting event type")
        if not isinstance(self.currency, str) or len(self.currency) != 3 or not self.currency.isascii() or not self.currency.isupper() or not self.currency.isalpha():
            raise ValueError("currency must be a three-letter uppercase code")
        effective = _timestamp(self.effective_at, "effective_at")
        created = _timestamp(self.created_at, "created_at")
        if self.effective_at > self.created_at:
            raise ValueError("effective_at cannot be later than created_at")
        if not isinstance(self.source_payload, bytes) or not self.source_payload or len(self.source_payload) > _MAX_SOURCE_BYTES:
            raise ValueError("source_payload must be non-empty bounded bytes")
        cash = _decimal(self.cash_delta, "cash_delta")
        if isinstance(self.quantity_delta, bool) or not isinstance(self.quantity_delta, int) or abs(self.quantity_delta) > _MAX_INTEGER:
            raise ValueError("quantity_delta must be a bounded integer")
        if self.instrument is not None:
            _identifier(self.instrument, "instrument", 64)
        if self.source_sequence is not None:
            _positive_int(self.source_sequence, "source_sequence")
        if self.source_signer_key_id is not None:
            _identifier(self.source_signer_key_id, "source_signer_key_id")
        if self.source_signature is not None and (
            not isinstance(self.source_signature, bytes) or not self.source_signature or len(self.source_signature) > 8192
        ):
            raise ValueError("source_signature must be bounded non-empty bytes")
        if (self.source_signer_key_id is None) != (self.source_signature is None):
            raise ValueError("source signer key and signature must be supplied together")
        if not isinstance(self.terms, Mapping):
            raise ValueError("terms must be a mapping")
        frozen_terms = _freeze_json(self.terms)
        terms_json = json.dumps(_thaw_json(frozen_terms), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        if len(terms_json.encode("utf-8")) > _MAX_TERMS_BYTES:
            raise ValueError("terms exceed size limit")
        if self.event_type in {"CASH_DEPOSIT", "CASH_WITHDRAWAL"}:
            if self.instrument is not None or self.quantity_delta != 0:
                raise ValueError("cash movement cannot change instrument quantity")
            principal_raw, fee_raw = frozen_terms.get("principal"), frozen_terms.get("fee")
            if not isinstance(principal_raw, str) or not isinstance(fee_raw, str):
                raise ValueError("cash movement requires decimal-string principal and fee terms")
            principal = _decimal(principal_raw, "terms.principal")
            fee = _decimal(fee_raw, "terms.fee")
            if principal <= 0 or fee < 0:
                raise ValueError("cash movement principal/fee is outside the permitted range")
            with localcontext() as context:
                context.prec = 512
                expected_delta = principal - fee if self.event_type == "CASH_DEPOSIT" else -(principal + fee)
            if self.event_type == "CASH_DEPOSIT" and fee > principal:
                raise ValueError("cash deposit fee cannot exceed principal")
            if cash != expected_delta or (self.event_type == "CASH_DEPOSIT" and cash <= 0):
                raise ValueError("cash movement delta does not match principal and fee")
        if self.event_type == "CASH_DIVIDEND":
            if self.instrument is None or self.quantity_delta != 0:
                raise ValueError("cash dividend requires an instrument")
            quantity = _positive_int(frozen_terms.get("eligible_quantity"), "terms.eligible_quantity")
            decimal_terms = {}
            for key in ("gross_per_share", "gross_amount", "withholding_amount", "net_amount"):
                raw = frozen_terms.get(key)
                if not isinstance(raw, str):
                    raise ValueError(f"cash dividend requires decimal-string {key}")
                decimal_terms[key] = _decimal(raw, f"terms.{key}")
            per_share = decimal_terms["gross_per_share"]
            gross = decimal_terms["gross_amount"]
            withholding = decimal_terms["withholding_amount"]
            net = decimal_terms["net_amount"]
            if per_share < 0 or gross <= 0 or withholding < 0 or net < 0:
                raise ValueError("cash dividend amounts must be nonnegative")
            with localcontext() as context:
                context.prec = 512
                expected_gross = per_share * quantity
                expected_net = gross - withholding
            if gross != expected_gross or net != expected_net or cash != net or cash < 0:
                raise ValueError("cash dividend amounts do not reconcile")
        if self.event_type in {"SPLIT", "REVERSE_SPLIT", "BONUS_SHARES"}:
            if self.instrument is None or cash != 0 or self.quantity_delta != 0:
                raise ValueError("share corporate action requires an instrument and zero cash_delta")
            _positive_int(frozen_terms.get("numerator"), "terms.numerator")
            _positive_int(frozen_terms.get("denominator"), "terms.denominator")
        source_hash = sha256(self.source_payload).hexdigest()
        identity = sha256(f"{self.source_namespace}\0{self.source_event_id}".encode("utf-8")).hexdigest()
        canonical = {
            "event_id": self.event_id, "account_id": self.account_id,
            "event_type": self.event_type, "source_namespace": self.source_namespace,
            "source_event_id": self.source_event_id, "currency": self.currency,
            "effective_at": effective, "created_at": created,
            "source_payload_sha256": source_hash, "cash_delta": str(cash),
            "instrument": self.instrument, "quantity_delta": self.quantity_delta,
            "source_sequence": self.source_sequence, "source_signer_key_id": self.source_signer_key_id,
            "source_signature_sha256": sha256(self.source_signature).hexdigest() if self.source_signature else None,
            "terms": json.loads(terms_json),
        }
        object.__setattr__(self, "cash_delta", cash)
        object.__setattr__(self, "terms", frozen_terms)
        object.__setattr__(self, "_terms_json", terms_json)
        object.__setattr__(self, "source_payload_sha256", source_hash)
        object.__setattr__(self, "idempotency_key", identity)
        object.__setattr__(self, "canonical_payload_sha256", sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest())


@dataclass(frozen=True)
class DualApprovalEvidence:
    approver_id: str
    request_sha256: str
    approved_at: datetime
    expires_at: datetime
    nonce: str
    signature: bytes

    def __post_init__(self):
        _identifier(self.approver_id, "approver_id")
        _identifier(self.nonce, "nonce")
        for name in ("request_sha256",):
            value = getattr(self, name)
            if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
                raise ValueError(f"{name} must be lowercase SHA-256")
        approved = _timestamp(self.approved_at, "approved_at")
        expires = _timestamp(self.expires_at, "expires_at")
        if self.expires_at <= self.approved_at:
            raise ValueError("approval expiry must follow approval time")
        if not isinstance(self.signature, bytes) or not self.signature or len(self.signature) > 8192:
            raise ValueError("approval signature must be bounded non-empty bytes")


def verify_source_evidence(
    event: AccountingEventEnvelope, *,
    verifier: Callable[[str, bytes, bytes], bool],
    trusted_signer_key_ids: frozenset[str],
) -> bool:
    if not isinstance(event, AccountingEventEnvelope) or not callable(verifier):
        raise TypeError("event and independent source verifier are required")
    if not isinstance(trusted_signer_key_ids, frozenset) or not trusted_signer_key_ids:
        raise ValueError("trusted signer key allowlist must be a non-empty frozenset")
    if event.source_signer_key_id not in trusted_signer_key_ids or event.source_signature is None:
        return False
    try:
        return verifier(event.source_signer_key_id, event.source_payload, event.source_signature) is True
    except Exception:
        return False


def verify_dual_approval(
    *, request_sha256: str, initiator_id: str,
    approvals: tuple[DualApprovalEvidence, ...], now: datetime,
    verifier: Callable[[str, str, datetime, datetime, str, bytes], bool],
) -> bool:
    if not isinstance(request_sha256, str) or len(request_sha256) != 64 or any(c not in "0123456789abcdef" for c in request_sha256):
        raise ValueError("request_sha256 must be lowercase SHA-256")
    initiator = _identifier(initiator_id, "initiator_id")
    _timestamp(now, "now")
    if not isinstance(approvals, tuple) or len(approvals) != 2 or not callable(verifier):
        return False
    approver_ids = set()
    nonces = set()
    for approval in approvals:
        if not isinstance(approval, DualApprovalEvidence):
            return False
        if approval.approver_id == initiator or approval.approver_id in approver_ids or approval.nonce in nonces:
            return False
        if approval.request_sha256 != request_sha256:
            return False
        if not (approval.approved_at <= now < approval.expires_at):
            return False
        try:
            accepted = verifier(
                approval.approver_id, approval.request_sha256,
                approval.approved_at, approval.expires_at,
                approval.nonce, approval.signature,
            )
        except Exception:
            return False
        if accepted is not True:
            return False
        approver_ids.add(approval.approver_id)
        nonces.add(approval.nonce)
    return True

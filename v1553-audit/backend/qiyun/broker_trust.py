"""Fail-closed verification of broker-signed evidence envelopes.

This module supplies the application-side verification algorithm. Production
must inject a linearizable trust-registry snapshot provider and an approved
asymmetric signature backend; this package does not implement either service.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import base64
import binascii
import json
from typing import Mapping, Protocol


REPORT_TYPES = frozenset({"ORDERS", "FILLS", "POSITIONS", "CASH"})
ENVELOPE_FIELDS = frozenset({
    "schema_version", "canonicalization_profile", "environment",
    "broker_source_id", "key_id", "account_id", "report_type",
    "source_sequence", "report_id", "as_of", "issued_at", "expires_at",
    "nonce", "payload_sha256", "payload", "signature_algorithm", "signature",
})


def _pairs_no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("signed envelope contains duplicate JSON keys")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"non-finite JSON number is forbidden: {value}")


def _validate_json_values(value, path="payload"):
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        raise ValueError(f"floating-point JSON values are forbidden at {path}; encode decimals as strings")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_values(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"non-string JSON object key at {path}")
            _validate_json_values(item, f"{path}.{key}")
        return
    raise ValueError(f"unsupported JSON value at {path}")


def canonical_json_bytes(value) -> bytes:
    _validate_json_values(value)
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("value cannot be represented by the canonical JSON profile") from exc


def _timestamp(value, field):
    if (not isinstance(value, str) or not value
            or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{field} must be a canonical ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _required_text(envelope, field, limit=256):
    value = envelope.get(field)
    if (not isinstance(value, str) or not value
            or value != value.strip() or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"invalid or non-canonical envelope field: {field}")
    return value


@dataclass(frozen=True)
class TrustSnapshot:
    """One atomic, current registry view for a source/account/environment/key."""
    source_id: str
    account_id: str
    environment: str
    report_types: tuple[str, ...]
    key_id: str
    public_key: bytes
    signature_algorithm: str
    status: str
    not_before: datetime
    not_after: datetime
    registry_version: int
    fetched_at: datetime


class TrustRegistry(Protocol):
    def is_source_authorized(self, *, account_id: str, source_id: str,
                             environment: str, report_type: str) -> bool:
        """Perform the preliminary account/source/environment/type scope lookup."""

    def snapshot(self, *, source_id: str, account_id: str, environment: str,
                 key_id: str) -> TrustSnapshot | None:
        """Return one linearizable current trust snapshot; fail on stale/unavailable state."""


class SignatureBackend(Protocol):
    def verify(self, *, algorithm: str, public_key: bytes,
               message: bytes, signature: bytes) -> bool:
        """Verify using an explicitly approved asymmetric algorithm."""


@dataclass(frozen=True)
class VerifiedBrokerReport:
    envelope: Mapping
    envelope_sha256: str
    registry_version: int
    key_id: str
    verified_at: datetime


def verify_broker_envelope(*, raw: bytes, registry: TrustRegistry,
                           signature_backend: SignatureBackend,
                           now: datetime | None = None,
                           max_clock_skew_seconds: int = 30,
                           max_registry_age_seconds: int = 15,
                           max_envelope_lifetime_seconds: int = 600) -> VerifiedBrokerReport:
    """Verify a complete signed envelope against exactly one current trust snapshot.

    Registry and signature services are injected. Missing, stale, revoked,
    malformed, mismatched, or unavailable trust always fails closed.
    """
    if not isinstance(raw, bytes) or not raw or len(raw) > 16 * 1024 * 1024:
        raise ValueError("raw signed envelope must be non-empty bytes within size limit")
    if isinstance(max_clock_skew_seconds, bool) or not isinstance(max_clock_skew_seconds, int) or max_clock_skew_seconds < 0:
        raise ValueError("invalid clock-skew policy")
    if isinstance(max_registry_age_seconds, bool) or not isinstance(max_registry_age_seconds, int) or max_registry_age_seconds < 0:
        raise ValueError("invalid registry freshness policy")
    if (isinstance(max_envelope_lifetime_seconds, bool)
            or not isinstance(max_envelope_lifetime_seconds, int)
            or max_envelope_lifetime_seconds <= 0):
        raise ValueError("invalid signed-envelope lifetime policy")
    now = now or datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("verification clock must be timezone-aware")
    now = now.astimezone(timezone.utc)

    try:
        envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_no_duplicates,
                              parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("invalid or ambiguous signed JSON envelope") from exc
    if not isinstance(envelope, dict) or set(envelope) != ENVELOPE_FIELDS:
        raise ValueError("signed envelope fields do not match the required schema")
    if (isinstance(envelope["schema_version"], bool) or not isinstance(envelope["schema_version"], int)
            or envelope["schema_version"] != 1 or envelope["canonicalization_profile"] != "JCS-LIKE-UTF8-V1"):
        raise ValueError("unsupported signed envelope schema/canonicalization profile")

    source_id = _required_text(envelope, "broker_source_id")
    key_id = _required_text(envelope, "key_id")
    account_id = _required_text(envelope, "account_id")
    environment = _required_text(envelope, "environment", 32)
    report_type = _required_text(envelope, "report_type", 32)
    _required_text(envelope, "report_id")
    nonce = _required_text(envelope, "nonce")
    algorithm = _required_text(envelope, "signature_algorithm", 64)
    if environment not in {"SANDBOX", "PRODUCTION"} or report_type not in REPORT_TYPES:
        raise ValueError("invalid environment or report type")
    sequence = envelope["source_sequence"]
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        raise ValueError("source_sequence must be a positive integer")
    if not isinstance(envelope["payload"], dict):
        raise ValueError("payload must be a JSON object")

    issued_at = _timestamp(envelope["issued_at"], "issued_at")
    expires_at = _timestamp(envelope["expires_at"], "expires_at")
    as_of = _timestamp(envelope["as_of"], "as_of")
    if expires_at <= issued_at or expires_at <= now:
        raise ValueError("signed report is expired or has invalid validity interval")
    if expires_at - issued_at > timedelta(seconds=max_envelope_lifetime_seconds):
        raise ValueError("signed report validity interval exceeds policy maximum")
    if issued_at > now + timedelta(seconds=max_clock_skew_seconds):
        raise ValueError("signed report issued_at is in the future")
    if as_of > now + timedelta(seconds=max_clock_skew_seconds):
        raise ValueError("signed report as_of is in the future")

    payload_digest = sha256(canonical_json_bytes(envelope["payload"])).hexdigest()
    if envelope["payload_sha256"] != payload_digest:
        raise ValueError("signed payload digest mismatch")
    try:
        signature = base64.b64decode(envelope["signature"], validate=True)
    except (ValueError, binascii.Error, TypeError) as exc:
        raise ValueError("signature must be valid base64") from exc
    if not signature:
        raise ValueError("empty signature")

    # Exactly one snapshot call: its implementation must be linearizable and
    # reject stale or unavailable registry state rather than returning cache.
    try:
        snapshot = registry.snapshot(source_id=source_id, account_id=account_id,
                                     environment=environment, key_id=key_id)
    except Exception as exc:
        raise PermissionError("current trust registry lookup failed") from exc
    if not isinstance(snapshot, TrustSnapshot):
        raise PermissionError("current trust registry snapshot unavailable")
    if (snapshot.source_id != source_id or snapshot.account_id != account_id
            or snapshot.environment != environment or snapshot.key_id != key_id):
        raise PermissionError("trust registry scope/key mismatch")
    if (snapshot.status != "ACTIVE" or not isinstance(snapshot.report_types, (tuple, list, set, frozenset))
            or report_type not in snapshot.report_types):
        raise PermissionError("broker source/key is inactive or report type is not authorized")
    if (isinstance(snapshot.registry_version, bool) or not isinstance(snapshot.registry_version, int)
            or snapshot.registry_version < 1):
        raise PermissionError("invalid trust registry version")
    for value in (snapshot.not_before, snapshot.not_after, snapshot.fetched_at):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise PermissionError("trust registry timestamps must be timezone-aware")
    if snapshot.fetched_at.astimezone(timezone.utc) > now + timedelta(seconds=max_clock_skew_seconds):
        raise PermissionError("trust registry snapshot timestamp is in the future")
    if now - snapshot.fetched_at.astimezone(timezone.utc) > timedelta(seconds=max_registry_age_seconds):
        raise PermissionError("trust registry snapshot is stale")
    if (now < snapshot.not_before.astimezone(timezone.utc)
            or now >= snapshot.not_after.astimezone(timezone.utc)
            or issued_at < snapshot.not_before.astimezone(timezone.utc)
            or issued_at >= snapshot.not_after.astimezone(timezone.utc)):
        raise PermissionError("broker signing key is outside its validity interval")
    if (snapshot.signature_algorithm != algorithm or not isinstance(snapshot.public_key, bytes)
            or not snapshot.public_key):
        raise PermissionError("signature algorithm/key mismatch")

    signed_fields = {key: value for key, value in envelope.items() if key != "signature"}
    signed_message = canonical_json_bytes(signed_fields)
    try:
        accepted = signature_backend.verify(algorithm=algorithm, public_key=snapshot.public_key,
                                            message=signed_message, signature=signature)
    except Exception as exc:
        raise PermissionError("asymmetric signature backend failed") from exc
    if accepted is not True:
        raise PermissionError("broker report signature verification failed")

    return VerifiedBrokerReport(
        envelope=envelope,
        envelope_sha256=sha256(raw).hexdigest(),
        registry_version=snapshot.registry_version,
        key_id=key_id,
        verified_at=now,
    )


class BrokerOrderTerminalReportVerifier:
    """Verify broker-signed ORDERS terminal reports and return per-report trust receipts."""

    def __init__(self, *, registry: TrustRegistry, signature_backend: SignatureBackend,
                 environment: str, clock=None,
                 max_envelope_lifetime_seconds: int = 600):
        if environment not in {"SANDBOX", "PRODUCTION"}:
            raise ValueError("order verifier environment must be SANDBOX or PRODUCTION")
        self.registry = registry
        self.signature_backend = signature_backend
        if (isinstance(max_envelope_lifetime_seconds, bool)
                or not isinstance(max_envelope_lifetime_seconds, int)
                or max_envelope_lifetime_seconds <= 0):
            raise ValueError("invalid signed-envelope lifetime policy")
        self.environment = environment
        self.clock = clock
        self.max_envelope_lifetime_seconds = max_envelope_lifetime_seconds

    def is_source_authorized(self, account_id: str, source_id: str) -> bool:
        lookup = getattr(self.registry, "is_source_authorized", None)
        if not callable(lookup):
            return False
        try:
            return lookup(account_id=account_id, source_id=source_id,
                          environment=self.environment, report_type="ORDERS") is True
        except Exception:
            return False

    def verify_with_receipt(self, *, source_id: str, account_id: str,
                            message: bytes, signature: str, signed_envelope: bytes,
                            order_id: str, source_sequence: int, status: str,
                            cumulative_filled_quantity: int, report_id: str,
                            nonce: str) -> VerifiedBrokerReport:
        if not isinstance(signed_envelope, bytes) or not signed_envelope:
            raise PermissionError("生产订单终态报告缺少原始券商签名信封")
        try:
            payload = json.loads(message.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("订单终态报告规范化消息无效") from exc
        if canonical_json_bytes(payload) != message:
            raise ValueError("订单终态报告消息不是规范化JSON")
        verified = verify_broker_envelope(
            raw=signed_envelope, registry=self.registry,
            signature_backend=self.signature_backend,
            **({"now": self.clock()} if self.clock is not None else {}),
            max_envelope_lifetime_seconds=self.max_envelope_lifetime_seconds,
        )
        envelope = verified.envelope
        if (envelope["environment"] != self.environment
                or envelope["report_type"] != "ORDERS"
                or envelope["account_id"] != account_id
                or envelope["broker_source_id"] != source_id
                or envelope["report_id"] != report_id
                or envelope["source_sequence"] != source_sequence
                or envelope["nonce"] != nonce
                or envelope["as_of"] != payload.get("as_of")
                or envelope["signature"] != signature
                or envelope["payload"] != payload
                or payload.get("order_id") != order_id
                or payload.get("status") != status
                or payload.get("cumulative_filled_quantity") != cumulative_filled_quantity):
            raise PermissionError("券商ORDERS签名信封与待确认订单终态报告不一致")
        return verified

    def verify(self, **kwargs) -> bool:
        self.verify_with_receipt(**kwargs)
        return True


class BrokerExecutionReportVerifier:
    """Adapt signed FILLS envelopes to the atomic execution-report contract.

    The preliminary scope check is intentionally non-authoritative. verify()
    invokes verify_broker_envelope(), which fetches a fresh trust snapshot and
    verifies the signature again before any fill can be committed.
    """

    def __init__(self, *, registry: TrustRegistry, signature_backend: SignatureBackend,
                 environment: str, clock=None,
                 max_envelope_lifetime_seconds: int = 600):
        if environment not in {"SANDBOX", "PRODUCTION"}:
            raise ValueError("execution verifier environment must be SANDBOX or PRODUCTION")
        self.registry = registry
        self.signature_backend = signature_backend
        if (isinstance(max_envelope_lifetime_seconds, bool)
                or not isinstance(max_envelope_lifetime_seconds, int)
                or max_envelope_lifetime_seconds <= 0):
            raise ValueError("invalid signed-envelope lifetime policy")
        self.environment = environment
        self.clock = clock
        self.max_envelope_lifetime_seconds = max_envelope_lifetime_seconds

    def is_source_authorized(self, account_id: str, source_id: str) -> bool:
        # The trust service must expose an account/source scope lookup. The result
        # is only an early gate; verify() independently fetches the key-specific,
        # current snapshot and verifies the signature.
        lookup = getattr(self.registry, "is_source_authorized", None)
        if not callable(lookup):
            return False
        try:
            return lookup(account_id=account_id, source_id=source_id,
                          environment=self.environment, report_type="FILLS") is True
        except Exception:
            return False

    def verify_with_receipt(self, report) -> VerifiedBrokerReport:
        """Verify once and return the exact immutable trust receipt for this report."""
        from .execution_evidence import execution_report_payload

        raw = getattr(report, "signed_envelope", None)
        if not isinstance(raw, bytes) or not raw:
            raise PermissionError("production成交报告缺少原始券商签名信封")
        verified = verify_broker_envelope(
            raw=raw, registry=self.registry,
            signature_backend=self.signature_backend,
            **({"now": self.clock()} if self.clock is not None else {}),
            max_envelope_lifetime_seconds=self.max_envelope_lifetime_seconds,
        )
        envelope = verified.envelope
        if (envelope["environment"] != self.environment
                or envelope["report_type"] != "FILLS"
                or envelope["account_id"] != report.account_id
                or envelope["broker_source_id"] != report.source_id
                or envelope["report_id"] != report.broker_execution_id
                or envelope["source_sequence"] != report.source_sequence
                or envelope["nonce"] != report.nonce
                or envelope["signature"] != report.source_signature
                or envelope["payload"] != execution_report_payload(report)):
            raise PermissionError("签名信封与待入账成交报告字段不一致")
        return verified

    def verify(self, report) -> bool:
        self.verify_with_receipt(report)
        return True

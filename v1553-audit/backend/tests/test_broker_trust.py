import base64
import json
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from qiyun.broker_trust import (
    TrustSnapshot, canonical_json_bytes, verify_broker_envelope,
    BrokerExecutionReportVerifier, BrokerOrderTerminalReportVerifier,
)
from qiyun.execution_evidence import ExecutionReport, execution_report_sha256


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


class Registry:
    def __init__(self, snapshot):
        self.value = snapshot
        self.calls = []

    def snapshot(self, **kwargs):
        self.calls.append(kwargs)
        return self.value

    def is_source_authorized(self, *, account_id, source_id, environment, report_type):
        return (self.value is not None and self.value.account_id == account_id
                and self.value.source_id == source_id and self.value.environment == environment
                and self.value.status == "ACTIVE" and report_type in self.value.report_types)


class SignatureBackend:
    def __init__(self, result=True):
        self.result = result
        self.calls = []

    def verify(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def make_envelope(**overrides):
    payload = {"cash": "100000.00", "positions": []}
    envelope = {
        "schema_version": 1,
        "canonicalization_profile": "JCS-LIKE-UTF8-V1",
        "environment": "SANDBOX",
        "broker_source_id": "broker-a",
        "key_id": "key-7",
        "account_id": "acct-1",
        "report_type": "CASH",
        "source_sequence": 17,
        "report_id": "report-17",
        "as_of": "2026-12-23T11:59:00Z",
        "issued_at": "2026-12-23T11:59:30Z",
        "expires_at": "2026-12-23T12:05:00Z",
        "nonce": "nonce-17",
        "payload_sha256": sha256(canonical_json_bytes(payload)).hexdigest(),
        "payload": payload,
        "signature_algorithm": "ED25519",
        "signature": base64.b64encode(b"signature").decode("ascii"),
    }
    envelope.update(overrides)
    return envelope


def make_registry(**overrides):
    values = dict(
        source_id="broker-a", account_id="acct-1", environment="SANDBOX",
        report_types=("CASH", "POSITIONS"), key_id="key-7", public_key=b"public-key",
        signature_algorithm="ED25519", status="ACTIVE",
        not_before=NOW - timedelta(days=1), not_after=NOW + timedelta(days=30),
        registry_version=9, fetched_at=NOW,
    )
    values.update(overrides)
    return Registry(TrustSnapshot(**values))


class BrokerTrustTests(unittest.TestCase):
    def verify(self, envelope=None, registry=None, backend=None, **kwargs):
        raw = json.dumps(envelope or make_envelope(), separators=(",", ":")).encode()
        return verify_broker_envelope(raw=raw, registry=registry or make_registry(),
                                      signature_backend=backend or SignatureBackend(),
                                      now=NOW, **kwargs)

    def test_valid_report_uses_one_current_snapshot_and_signed_envelope(self):
        registry, backend = make_registry(), SignatureBackend()
        result = self.verify(registry=registry, backend=backend)
        self.assertEqual(result.registry_version, 9)
        self.assertEqual(result.key_id, "key-7")
        self.assertEqual(len(registry.calls), 1)
        self.assertEqual(backend.calls[0]["algorithm"], "ED25519")
        self.assertIn(b'"payload_sha256"', backend.calls[0]["message"])

    def test_duplicate_json_keys_rejected_before_registry_lookup(self):
        raw = b'{"schema_version":1,"schema_version":1}'
        registry = make_registry()
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            verify_broker_envelope(raw=raw, registry=registry,
                                   signature_backend=SignatureBackend(), now=NOW)
        self.assertEqual(registry.calls, [])

    def test_unknown_extra_or_missing_fields_rejected(self):
        for change in ({"extra": "x"}, {"nonce": None}):
            envelope = make_envelope(**change)
            if change == {"nonce": None}:
                envelope.pop("nonce")
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(envelope=envelope)

    def test_payload_tampering_rejected_before_registry_lookup(self):
        envelope = make_envelope()
        envelope["payload"]["cash"] = "1.00"
        registry = make_registry()
        with self.assertRaisesRegex(ValueError, "digest"):
            self.verify(envelope=envelope, registry=registry)
        self.assertEqual(registry.calls, [])

    def test_decimal_float_and_non_finite_values_rejected(self):
        with self.assertRaisesRegex(ValueError, "floating-point"):
            canonical_json_bytes({"price": 1.25})
        with self.assertRaises(ValueError):
            self.verify(envelope=make_envelope(expires_at="2026-12-23T11:59:59Z"))

    def test_signed_envelope_lifetime_is_bounded(self):
        with self.assertRaisesRegex(ValueError, "validity interval exceeds"):
            self.verify(envelope=make_envelope(expires_at="2026-12-23T12:20:00Z"))
        with self.assertRaisesRegex(ValueError, "lifetime policy"):
            self.verify(max_envelope_lifetime_seconds=True)

    def test_revoked_expired_or_wrong_scope_key_rejected(self):
        cases = [
            {"status": "REVOKED"},
            {"not_after": NOW},
            {"account_id": "other-account"},
            {"report_types": ("POSITIONS",)},
        ]
        for change in cases:
            with self.subTest(change=change), self.assertRaises(PermissionError):
                self.verify(registry=make_registry(**change))

    def test_stale_registry_and_registry_outage_fail_closed(self):
        stale = make_registry(fetched_at=NOW - timedelta(seconds=16))
        with self.assertRaisesRegex(PermissionError, "stale"):
            self.verify(registry=stale)
        unavailable = Registry(None)
        with self.assertRaises(PermissionError):
            self.verify(registry=unavailable)

        class BrokenRegistry:
            def snapshot(self, **kwargs):
                raise TimeoutError("registry unavailable")

        with self.assertRaisesRegex(PermissionError, "lookup failed"):
            self.verify(registry=BrokenRegistry())

    def test_signature_backend_must_return_literal_true(self):
        for value in (False, 1, None):
            with self.subTest(value=value), self.assertRaises(PermissionError):
                self.verify(backend=SignatureBackend(value))

    def test_boolean_schema_version_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "schema"):
            self.verify(envelope=make_envelope(schema_version=True))

    def test_future_report_and_wrong_environment_rejected(self):
        with self.assertRaisesRegex(ValueError, "future"):
            self.verify(envelope=make_envelope(issued_at="2026-12-23T12:01:00Z"))
        with self.assertRaisesRegex(PermissionError, "scope"):
            self.verify(registry=make_registry(environment="PRODUCTION"))

    def test_signature_is_bound_to_every_envelope_field(self):
        backend = SignatureBackend()
        self.verify(envelope=make_envelope(report_id="other-id"), backend=backend)
        message = backend.calls[0]["message"]
        self.assertIn(b"other-id", message)
        self.assertIn(b"nonce-17", message)
        self.assertIn(b"2026-12-23T11:59:30Z", message)

    def test_identity_fields_and_timestamps_reject_padding_and_controls(self):
        for field, value in (
            ("broker_source_id", " broker-a"),
            ("key_id", "key-7 "),
            ("account_id", "acct-1\\n"),
            ("report_id", "report-17\\x00"),
            ("nonce", " nonce-17"),
            ("signature_algorithm", "ED25519\\t"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "envelope field"):
                self.verify(envelope=make_envelope(**{field: value}))
        for field in ("issued_at", "expires_at", "as_of"):
            with self.subTest(timestamp=field), self.assertRaisesRegex(ValueError, "canonical ISO"):
                self.verify(envelope=make_envelope(**{field: " 2026-12-23T11:59:30Z"}))


    def test_execution_report_adapter_verifies_raw_envelope_and_exact_business_payload(self):
        from dataclasses import replace
        from datetime import datetime, timezone
        when = datetime(2026, 12, 23, 11, 59, 30, tzinfo=timezone.utc)
        report = ExecutionReport(
            account_id="acct-1", source_id="broker-a", broker_execution_id="exec-17",
            source_sequence=17, cumulative_filled_quantity=100, order_id="order-9",
            instrument="600000.SH", side="BUY", quantity=100, price="10.00",
            fees="5.00", executed_at=when, nonce="nonce-17", content_sha256="",
            source_signature=base64.b64encode(b"signature").decode("ascii"))
        report = replace(report, content_sha256=execution_report_sha256(report))
        from qiyun.execution_evidence import execution_report_payload
        payload = execution_report_payload(report)
        envelope = make_envelope(
            environment="SANDBOX", broker_source_id="broker-a", account_id="acct-1",
            report_type="FILLS", source_sequence=17, report_id="exec-17",
            nonce="nonce-17", payload=payload,
            payload_sha256=sha256(canonical_json_bytes(payload)).hexdigest())
        raw = json.dumps(envelope, separators=(",", ":")).encode()
        report = replace(report, signed_envelope=raw)
        registry = make_registry(report_types=("FILLS",))
        adapter = BrokerExecutionReportVerifier(
            registry=registry, signature_backend=SignatureBackend(),
            environment="SANDBOX", clock=lambda: NOW)
        self.assertIs(adapter.is_source_authorized("acct-1", "broker-a"), True)
        receipt = adapter.verify_with_receipt(report)
        self.assertEqual(receipt.key_id, "key-7")
        self.assertEqual(receipt.registry_version, 9)
        self.assertEqual(receipt.envelope_sha256, sha256(raw).hexdigest())
        self.assertEqual(receipt.verified_at, NOW)
        self.assertIs(adapter.verify(report), True)
        self.assertEqual(len(registry.calls), 2)

    def test_execution_report_adapter_rejects_payload_substitution_and_missing_envelope(self):
        from dataclasses import replace
        from datetime import datetime, timezone
        when = datetime(2026, 12, 23, 11, 59, 30, tzinfo=timezone.utc)
        report = ExecutionReport(
            account_id="acct-1", source_id="broker-a", broker_execution_id="exec-17",
            source_sequence=17, cumulative_filled_quantity=100, order_id="order-9",
            instrument="600000.SH", side="BUY", quantity=100, price="10.00",
            fees="5.00", executed_at=when, nonce="nonce-17", content_sha256="",
            source_signature=base64.b64encode(b"signature").decode("ascii"))
        report = replace(report, content_sha256=execution_report_sha256(report))
        registry = make_registry(report_types=("FILLS",))
        adapter = BrokerExecutionReportVerifier(
            registry=registry, signature_backend=SignatureBackend(),
            environment="SANDBOX", clock=lambda: NOW)
        with self.assertRaisesRegex(PermissionError, "缺少原始"):
            adapter.verify(report)
        from qiyun.execution_evidence import execution_report_payload
        payload = execution_report_payload(report)
        payload["price"] = "999.00"
        envelope = make_envelope(
            report_type="FILLS", report_id="exec-17", source_sequence=17,
            nonce="nonce-17", payload=payload,
            payload_sha256=sha256(canonical_json_bytes(payload)).hexdigest())
        report = replace(report, signed_envelope=json.dumps(envelope).encode())
        with self.assertRaisesRegex(PermissionError, "字段不一致"):
            adapter.verify(report)

    def test_execution_report_adapter_fails_closed_without_scope_lookup(self):
        class NoScopeRegistry:
            def snapshot(self, **kwargs):
                return make_registry(report_types=("FILLS",)).value
        adapter = BrokerExecutionReportVerifier(
            registry=NoScopeRegistry(), signature_backend=SignatureBackend(),
            environment="SANDBOX", clock=lambda: NOW)
        self.assertIs(adapter.is_source_authorized("acct-1", "broker-a"), False)


    def test_broker_adapters_reject_invalid_envelope_lifetime_policy(self):
        registry = make_registry()
        for adapter_type in (BrokerExecutionReportVerifier, BrokerOrderTerminalReportVerifier):
            with self.subTest(adapter=adapter_type.__name__), self.assertRaisesRegex(
                    ValueError, "lifetime policy"):
                adapter_type(
                    registry=registry, signature_backend=SignatureBackend(),
                    environment="SANDBOX", max_envelope_lifetime_seconds=True)

    def test_order_terminal_adapter_binds_signed_ORDERS_envelope_and_receipt(self):
        payload = {
            "order_id": "order-55",
            "account_id": "acct-1",
            "source_id": "broker-a",
            "source_sequence": 55,
            "status": "CANCELLED",
            "cumulative_filled_quantity": 100,
            "order_quantity": 200,
            "instrument": "600000.SH",
            "side": "BUY",
            "as_of": "2026-12-23T11:59:00+00:00",
            "nonce": "terminal-nonce-55",
        }
        message = canonical_json_bytes(payload)
        envelope = make_envelope(
            environment="SANDBOX", broker_source_id="broker-a",
            account_id="acct-1", report_type="ORDERS",
            source_sequence=55, report_id="terminal-report-55",
            as_of="2026-12-23T11:59:00+00:00", nonce="terminal-nonce-55",
            payload=payload, payload_sha256=sha256(message).hexdigest())
        raw = json.dumps(envelope, separators=(",", ":")).encode()
        registry = make_registry(report_types=("ORDERS",))
        adapter = BrokerOrderTerminalReportVerifier(
            registry=registry, signature_backend=SignatureBackend(),
            environment="SANDBOX", clock=lambda: NOW)
        self.assertIs(adapter.is_source_authorized("acct-1", "broker-a"), True)
        receipt = adapter.verify_with_receipt(
            source_id="broker-a", account_id="acct-1", message=message,
            signature=envelope["signature"], signed_envelope=raw,
            order_id="order-55", source_sequence=55, status="CANCELLED",
            cumulative_filled_quantity=100, report_id="terminal-report-55",
            nonce="terminal-nonce-55")
        self.assertEqual(receipt.key_id, "key-7")
        self.assertEqual(receipt.registry_version, 9)
        self.assertEqual(receipt.envelope_sha256, sha256(raw).hexdigest())
        self.assertEqual(len(registry.calls), 1)

        with self.assertRaisesRegex(PermissionError, "不一致"):
            adapter.verify_with_receipt(
                source_id="broker-a", account_id="acct-1", message=message,
                signature=envelope["signature"], signed_envelope=raw,
                order_id="order-55", source_sequence=55, status="REJECTED",
                cumulative_filled_quantity=100, report_id="terminal-report-55",
                nonce="terminal-nonce-55")

if __name__ == "__main__":
    unittest.main()

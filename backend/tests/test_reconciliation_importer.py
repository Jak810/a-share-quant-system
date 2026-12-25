"""Fail-closed contract tests for the non-operational reconciliation importer."""
import unittest
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timezone

from qiyun.reconciliation_importer import (
    ReconciliationAuthorizationEnvelope,
    ReconciliationImportScope,
    ReconciliationOnlyImporter,
)


def valid_envelope(**overrides):
    values = {
        "environment": "test",
        "broker_source_id": "synthetic-broker",
        "account_id": "synthetic-account",
        "order_id": "synthetic-order",
        "evidence_digest": "a" * 64,
        "operation": "IMPORT_VERIFIED_MISSING_FILL",
        "quantity_limit": 10,
        "stream_namespace": "synthetic",
        "stream_id": "stream-1",
        "stream_epoch": 3,
        "not_before": "2026-01-01T00:00:00Z",
        "expires_at": "2027-01-01T00:05:00+00:00",
        "nonce": "one-time-nonce",
        "approver_ids": ("approver-a", "approver-b"),
        "signature": b"synthetic-signature-not-trusted",
    }
    values.update(overrides)
    return ReconciliationAuthorizationEnvelope(**values)


def valid_scope(**overrides):
    values = {
        "environment": "test",
        "broker_source_id": "synthetic-broker",
        "account_id": "synthetic-account",
        "order_id": "synthetic-order",
        "evidence_digest": "a" * 64,
        "stream_namespace": "synthetic",
        "stream_id": "stream-1",
        "stream_epoch": "3",
    }
    values.update(overrides)
    return ReconciliationImportScope(**values)


class ReconciliationOnlyImporterFailClosedTests(unittest.TestCase):
    def test_feature_is_disabled_by_default(self):
        importer = ReconciliationOnlyImporter()
        self.assertFalse(importer.feature_enabled)
        self.assertFalse(importer.readiness["operational"])
        self.assertFalse(importer.readiness["feature_enabled"])

    def test_readiness_lists_production_trust_and_atomicity_gaps(self):
        readiness = ReconciliationOnlyImporter().readiness
        required = set(readiness["missing_controls"])
        self.assertIn("broker-native signature and identity verification", required)
        self.assertIn("independent dual-control approver identities", required)
        self.assertIn("one-time authorization nonce consumption", required)
        self.assertIn("broker stream namespace/id/epoch fencing", required)
        self.assertIn("immutable evidence archive", required)
        self.assertIn("multi-host serialization and crash recovery", required)
        self.assertIn(
            "independent full-account reconciliation before separate dual-control unlock",
            required,
        )

    def test_cannot_enable_incomplete_importer(self):
        with self.assertRaisesRegex(PermissionError, "禁止启用"):
            ReconciliationOnlyImporter(feature_enabled=True)

    def test_import_attempt_never_writes_or_claims_success(self):
        importer = ReconciliationOnlyImporter()
        with self.assertRaisesRegex(PermissionError, "拒绝任何写入"):
            importer.import_missing_fill(
                scope=valid_scope(stream_epoch="1"),
                authorization_envelope={"synthetic": True},
                broker_execution_evidence={"synthetic": True},
            )

    def test_repeated_same_nonce_attempts_remain_denied(self):
        importer = ReconciliationOnlyImporter()
        envelope = valid_envelope()
        scope = valid_scope()
        for _ in range(2):
            with self.assertRaisesRegex(PermissionError, "拒绝任何写入"):
                importer.import_missing_fill(
                    scope=scope,
                    authorization_envelope=envelope,
                    broker_execution_evidence=b"synthetic-evidence",
                )
        # This proves fail-closed behavior only; it does NOT implement nonce storage/replay defense.

    def test_importer_cannot_release_reconciliation_lock(self):
        importer = ReconciliationOnlyImporter()
        with self.assertRaisesRegex(PermissionError, "无权解除对账锁"):
            importer.release_reconciliation_lock(
                account_id="synthetic-account",
                authorization_envelope={"synthetic": True},
            )

    def test_feature_gate_rejects_non_boolean_values(self):
        for value in (1, "true", None):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    ReconciliationOnlyImporter(feature_enabled=value)

    def test_authorization_envelope_accepts_structurally_valid_shape_only(self):
        envelope = valid_envelope()
        self.assertEqual(envelope.quantity_limit, 10)
        self.assertEqual(envelope.stream_epoch, 3)
        self.assertEqual(envelope.signature, b"synthetic-signature-not-trusted")
        self.assertFalse(ReconciliationOnlyImporter().readiness["operational"])

    def test_authorization_envelope_is_immutable(self):
        envelope = valid_envelope()
        with self.assertRaises(FrozenInstanceError):
            envelope.nonce = "changed"

    def test_authorization_envelope_rejects_wrong_operation(self):
        with self.assertRaisesRegex(ValueError, "operation"):
            valid_envelope(operation="UNLOCK_ACCOUNT")

    def test_authorization_envelope_rejects_bool_quantity_and_epoch(self):
        for field, value in (("quantity_limit", True), ("stream_epoch", False)):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    valid_envelope(**{field: value})

    def test_authorization_envelope_rejects_invalid_digest(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            valid_envelope(evidence_digest="A" * 64)

    def test_authorization_envelope_rejects_expiry_and_naive_timestamps(self):
        with self.assertRaisesRegex(ValueError, "expires_at必须晚于"):
            valid_envelope(expires_at="2025-12-31T23:59:59Z")
        with self.assertRaisesRegex(ValueError, "必须为带时区"):
            valid_envelope(not_before="2026-01-01T00:00:00")

    def test_authorization_envelope_requires_distinct_dual_approvers(self):
        with self.assertRaisesRegex(ValueError, "至少两个"):
            valid_envelope(approver_ids=("same", "same"))
        with self.assertRaisesRegex(ValueError, "至少两个"):
            valid_envelope(approver_ids=("only-one",))

    def test_authorization_envelope_rejects_missing_signature_bytes(self):
        with self.assertRaisesRegex(ValueError, "signature"):
            valid_envelope(signature=b"")

    def test_scope_rejects_malformed_evidence_digest(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            valid_scope(evidence_digest="not-a-digest")

    def test_exact_scope_binding_and_quantity_limit(self):
        envelope = valid_envelope()
        envelope.validate_scope(
            valid_scope(), requested_quantity=10,
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        with self.assertRaisesRegex(PermissionError, "数量超过"):
            envelope.validate_scope(
                valid_scope(), requested_quantity=11,
                now=datetime(2026, 6, 1, tzinfo=timezone.utc),
            )

    def test_scope_binding_rejects_each_identity_and_stream_mismatch(self):
        envelope = valid_envelope()
        for field, value in (
            ("environment", "production"),
            ("broker_source_id", "other-broker"),
            ("account_id", "other-account"),
            ("order_id", "other-order"),
            ("evidence_digest", "b" * 64),
            ("stream_namespace", "other-namespace"),
            ("stream_id", "other-stream"),
            ("stream_epoch", "2"),
        ):
            with self.subTest(field=field):
                with self.assertRaisesRegex(PermissionError, field):
                    envelope.validate_scope(
                        replace(valid_scope(), **{field: value}),
                        requested_quantity=1,
                        now=datetime(2026, 6, 1, tzinfo=timezone.utc),
                    )

    def test_scope_binding_rejects_before_activation_and_after_expiry(self):
        envelope = valid_envelope()
        with self.assertRaisesRegex(PermissionError, "尚未生效"):
            envelope.validate_scope(
                valid_scope(), requested_quantity=1,
                now=datetime(2025, 12, 31, 23, 59, tzinfo=timezone.utc),
            )
        with self.assertRaisesRegex(PermissionError, "已过期"):
            envelope.validate_scope(
                valid_scope(), requested_quantity=1,
                now=datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc),
            )

    def test_scope_binding_rejects_naive_current_time(self):
        with self.assertRaisesRegex(ValueError, "now必须"):
            valid_envelope().validate_scope(
                valid_scope(), requested_quantity=1,
                now=datetime(2026, 6, 1),
            )


    def test_scope_rejects_noncanonical_stream_epoch(self):
        for value in ("-1", "+1", "01", "epoch-1", "１"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "规范的非负十进制"):
                    valid_scope(stream_epoch=value)
        with self.assertRaisesRegex(ValueError, "非空字符串"):
            valid_scope(stream_epoch="")
        self.assertEqual(valid_scope(stream_epoch="0").stream_epoch, "0")


    def test_scope_validator_rejects_nonpositive_or_boolean_requested_quantity(self):
        envelope = valid_envelope()
        for quantity in (0, -1, True, 1.5):
            with self.subTest(quantity=quantity):
                with self.assertRaisesRegex(ValueError, "requested_quantity必须"):
                    envelope.validate_scope(
                        valid_scope(), requested_quantity=quantity,
                        now=datetime(2026, 6, 1, tzinfo=timezone.utc),
                    )

    def test_scope_validator_rejects_non_datetime_now(self):
        with self.assertRaisesRegex(ValueError, "now必须"):
            valid_envelope().validate_scope(
                valid_scope(), requested_quantity=1, now="2026-06-01T00:00:00Z"
            )


if __name__ == "__main__":
    unittest.main()

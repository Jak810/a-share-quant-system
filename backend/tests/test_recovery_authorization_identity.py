"""Canonical identity-field regressions for recovery authorization envelopes."""
import unittest

from qiyun.reconciliation_importer import (
    ReconciliationAuthorizationEnvelope,
    ReconciliationImportScope,
)


def envelope(**overrides):
    values = {
        "environment": "paper",
        "broker_source_id": "fixture-source",
        "account_id": "acct-1",
        "order_id": "order-1",
        "evidence_digest": "a" * 64,
        "operation": "IMPORT_VERIFIED_MISSING_FILL",
        "quantity_limit": 100,
        "stream_namespace": "execution",
        "stream_id": "stream-1",
        "stream_epoch": 1,
        "not_before": "2026-01-01T00:00:00Z",
        "expires_at": "2027-01-01T00:00:00Z",
        "nonce": "nonce-1",
        "approver_ids": ("research-approver", "risk-approver"),
        "signature": b"synthetic-only",
    }
    values.update(overrides)
    return ReconciliationAuthorizationEnvelope(**values)


class RecoveryAuthorizationIdentityCanonicalizationTests(unittest.TestCase):
    def test_scope_rejects_leading_or_trailing_whitespace_in_identity_fields(self):
        for field in ("environment", "broker_source_id", "account_id", "order_id",
                      "stream_namespace", "stream_id", "stream_epoch"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, "首尾空白"):
                    ReconciliationImportScope(
                        environment="paper" if field != "environment" else " paper",
                        broker_source_id="fixture-source" if field != "broker_source_id" else "fixture-source ",
                        account_id="acct-1" if field != "account_id" else " acct-1",
                        order_id="order-1" if field != "order_id" else "order-1 ",
                        evidence_digest="a" * 64,
                        stream_namespace="execution" if field != "stream_namespace" else " execution",
                        stream_id="stream-1" if field != "stream_id" else "stream-1 ",
                        stream_epoch="1" if field != "stream_epoch" else " 1",
                    )

    def test_scope_rejects_control_characters_in_identity_fields(self):
        with self.assertRaisesRegex(ValueError, "控制字符"):
            ReconciliationImportScope(
                environment="paper",
                broker_source_id="fixture\x00source",
                account_id="acct-1",
                order_id="order-1",
                evidence_digest="a" * 64,
                stream_namespace="execution",
                stream_id="stream-1",
                stream_epoch="1",
            )

    def test_approver_ids_reject_whitespace_padded_identity(self):
        with self.assertRaisesRegex(ValueError, "规范化"):
            envelope(approver_ids=("research-approver", " risk-approver"))

    def test_approver_ids_reject_control_characters(self):
        with self.assertRaisesRegex(ValueError, "规范化"):
            envelope(approver_ids=("research\napprover", "risk-approver"))

    def test_approver_ids_reject_overlong_identity(self):
        with self.assertRaisesRegex(ValueError, "规范化"):
            envelope(approver_ids=("a" * 257, "risk-approver"))

    def test_canonical_identifiers_remain_accepted(self):
        item = envelope()
        self.assertEqual(item.approver_ids, ("research-approver", "risk-approver"))


if __name__ == "__main__":
    unittest.main()

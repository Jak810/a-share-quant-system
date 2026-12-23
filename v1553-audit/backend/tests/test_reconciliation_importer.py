"""Fail-closed contract tests for the non-operational reconciliation importer."""
import unittest

from qiyun.reconciliation_importer import (
    ReconciliationImportScope,
    ReconciliationOnlyImporter,
)


class ReconciliationOnlyImporterFailClosedTests(unittest.TestCase):
    def test_feature_is_disabled_by_default(self):
        importer = ReconciliationOnlyImporter()
        self.assertFalse(importer.feature_enabled)

    def test_cannot_enable_incomplete_importer(self):
        with self.assertRaisesRegex(PermissionError, "禁止启用"):
            ReconciliationOnlyImporter(feature_enabled=True)

    def test_import_attempt_never_writes_or_claims_success(self):
        importer = ReconciliationOnlyImporter()
        scope = ReconciliationImportScope(
            environment="test",
            broker_source_id="synthetic-broker",
            account_id="synthetic-account",
            order_id="synthetic-order",
            evidence_digest="a" * 64,
            stream_namespace="synthetic",
            stream_id="stream-1",
            stream_epoch="epoch-1",
        )
        with self.assertRaisesRegex(PermissionError, "拒绝任何写入"):
            importer.import_missing_fill(
                scope=scope,
                authorization_envelope={"synthetic": True},
                broker_execution_evidence={"synthetic": True},
            )

    def test_feature_gate_rejects_non_boolean_values(self):
        for value in (1, "true", None):
            with self.subTest(value=value):
                with self.assertRaises(TypeError):
                    ReconciliationOnlyImporter(feature_enabled=value)


if __name__ == "__main__":
    unittest.main()

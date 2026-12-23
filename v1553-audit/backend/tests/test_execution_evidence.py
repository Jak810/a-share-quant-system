import unittest
from datetime import datetime, timezone
from dataclasses import replace

from qiyun.execution_evidence import (
    ExecutionReport, execution_report_sha256, verify_execution_report,
)


class AcceptVerifier:
    def is_source_authorized(self, account_id, source_id):
        return account_id == "acct" and source_id == "broker-fixture"

    def verify(self, report):
        return report.source_signature == "fixture-valid"


class ExecutionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.when = datetime(2026, 12, 21, 10, tzinfo=timezone.utc)
        report = ExecutionReport(
            account_id="acct", source_id="broker-fixture", broker_execution_id="exec-1",
            source_sequence=8, cumulative_filled_quantity=100, order_id="order-1",
            instrument="600000.SH", side="BUY", quantity=100, price="10.00",
            fees="5.00", executed_at=self.when, nonce="n-1", content_sha256="",
            source_signature="fixture-valid")
        self.report = replace(report, content_sha256=execution_report_sha256(report))

    def verify(self, report=None, verifier=None, **overrides):
        args = dict(account_id="acct", order_id="order-1", instrument="600000.SH",
                    side="BUY", quantity=100, price="10", fees="5",
                    executed_at=self.when, prior_cumulative_quantity=0)
        args.update(overrides)
        return verify_execution_report(report=report or self.report,
            verifier=verifier or AcceptVerifier(), **args)

    def test_independently_verified_exact_binding(self):
        self.assertEqual(self.verify(), self.report.content_sha256)

    def test_missing_verifier_fails_closed(self):
        with self.assertRaises(PermissionError):
            verify_execution_report(
                report=self.report, verifier=None, account_id="acct", order_id="order-1",
                instrument="600000.SH", side="BUY", quantity=100, price="10", fees="5",
                executed_at=self.when)

    def test_forged_signature_rejected(self):
        with self.assertRaises(PermissionError):
            self.verify(verifier=AcceptVerifier(), report=replace(self.report, source_signature="forged"))

    def test_price_tampering_rejected(self):
        with self.assertRaisesRegex(ValueError, "价格"):
            self.verify(price="10.01")

    def test_wrong_cumulative_quantity_rejected(self):
        with self.assertRaisesRegex(ValueError, "累计"):
            self.verify(report=replace(self.report, cumulative_filled_quantity=200,
                                       content_sha256=""))

    def test_report_hash_tampering_rejected(self):
        with self.assertRaisesRegex(ValueError, "哈希"):
            self.verify(report=replace(self.report, content_sha256="0" * 64))

    def test_duplicate_or_invalid_sequence_rejected(self):
        with self.assertRaisesRegex(ValueError, "序号"):
            self.verify(report=replace(self.report, source_sequence=0, content_sha256=""))

    def test_order_binding_rejected(self):
        with self.assertRaisesRegex(ValueError, "绑定"):
            self.verify(order_id="other-order")

    def test_non_integer_source_sequence_rejected(self):
        with self.assertRaisesRegex(ValueError, "正整数"):
            self.verify(report=replace(self.report, source_sequence="8", content_sha256=""))

    def test_boolean_prior_cumulative_quantity_rejected(self):
        with self.assertRaisesRegex(ValueError, "此前累计"):
            self.verify(prior_cumulative_quantity=True)

    def test_report_hash_format_rejected(self):
        with self.assertRaisesRegex(ValueError, "哈希格式"):
            self.verify(report=replace(self.report, content_sha256="not-a-digest"))


    def test_equivalent_timezone_offsets_have_same_canonical_digest(self):
        from datetime import timedelta
        offset_report = replace(
            self.report,
            executed_at=self.when.astimezone(timezone(timedelta(hours=8))),
            content_sha256="",
        )
        offset_report = replace(
            offset_report,
            content_sha256=execution_report_sha256(offset_report),
        )
        self.assertEqual(execution_report_sha256(offset_report), self.report.content_sha256)

    def test_verifier_must_return_literal_true_not_truthy_value(self):
        class TruthyVerifier:
            def is_source_authorized(self, account_id, source_id):
                return True

            def verify(self, report):
                return 1

        with self.assertRaisesRegex(PermissionError, "身份/签名验证失败"):
            self.verify(verifier=TruthyVerifier())

    def test_verifier_exception_fails_closed(self):
        class BrokenVerifier:
            def is_source_authorized(self, account_id, source_id):
                return True

            def verify(self, report):
                raise RuntimeError("synthetic verifier outage")

        with self.assertRaisesRegex(PermissionError, "验证异常"):
            self.verify(verifier=BrokenVerifier())

    def test_naive_execution_timestamp_is_rejected_before_verification(self):
        class MustNotRunVerifier:
            def verify(self, report):
                raise AssertionError("verifier must not run for malformed timestamp")

        with self.assertRaisesRegex(ValueError, "必须带时区"):
            self.verify(
                report=replace(self.report, executed_at=datetime(2026, 12, 21, 10),
                               content_sha256=""),
                verifier=MustNotRunVerifier(),
            )


    def test_source_id_must_be_authorized_for_exact_account(self):
        changed = replace(self.report, source_id="untrusted-source", content_sha256="")
        changed = replace(changed, content_sha256=execution_report_sha256(changed))
        with self.assertRaisesRegex(PermissionError, "未获该账户授权"):
            self.verify(report=changed)

    def test_report_identity_fields_reject_padding_and_controls(self):
        for field, value in (
            ("account_id", " acct"),
            ("source_id", "broker\\nfixture"),
            ("broker_execution_id", "exec-1 "),
            ("order_id", "order-1\\x00"),
            ("instrument", "600000.SH\\t"),
            ("nonce", " n-1"),
            ("source_signature", "fixture-valid\\n"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "规范化"):
                self.verify(report=replace(self.report, **{field: value}))

    def test_decimal_strings_reject_padding_and_control_characters(self):
        with self.assertRaisesRegex(ValueError, "规范化十进制"):
            self.verify(report=replace(self.report, price=" 10.00"))
        with self.assertRaisesRegex(ValueError, "规范化十进制"):
            self.verify(report=replace(self.report, fees="5.00\\n"))

    def test_requested_fill_quantity_rejects_boolean_and_nonpositive_values(self):
        for value in (True, False, 0, -1, 100.0):
            with self.subTest(quantity=value), self.assertRaisesRegex(ValueError, "待入账成交数量"):
                self.verify(quantity=value)

    def test_expected_execution_timestamp_must_be_aware(self):
        with self.assertRaisesRegex(ValueError, "待入账成交执行时间必须带时区"):
            self.verify(executed_at=datetime(2026, 12, 21, 10))

    def test_signed_envelope_shape_is_bounded_when_present(self):
        for value in ("not-bytes", b"", b"x" * 65537):
            with self.subTest(value=type(value).__name__), self.assertRaisesRegex(ValueError, "signed_envelope"):
                self.verify(report=replace(self.report, signed_envelope=value))

    def test_receipt_verifier_returns_receipt_without_weakening_boolean_gate(self):
        class ReceiptVerifier:
            def is_source_authorized(self, account_id, source_id):
                return True

            def verify_with_receipt(self, report):
                return {"key_id": "fixture-key", "verified": True}

            def verify(self, report):
                raise AssertionError("receipt verifier should be used")

        digest, receipt = self.verify(verifier=ReceiptVerifier(), include_receipt=True)
        self.assertEqual(digest, self.report.content_sha256)
        self.assertEqual(receipt, {"key_id": "fixture-key", "verified": True})

        class EmptyReceiptVerifier(ReceiptVerifier):
            def verify_with_receipt(self, report):
                return None

        with self.assertRaisesRegex(PermissionError, "身份/签名验证失败"):
            self.verify(verifier=EmptyReceiptVerifier())

    def test_verifier_without_independent_source_registry_fails_closed(self):
        class SignatureOnly:
            def verify(self, report):
                return True

        with self.assertRaisesRegex(PermissionError, "信任注册表"):
            self.verify(verifier=SignatureOnly())

    def test_source_registry_must_return_literal_true(self):
        class TruthySourceRegistry:
            def is_source_authorized(self, account_id, source_id):
                return 1

            def verify(self, report):
                return True

        with self.assertRaisesRegex(PermissionError, "未获该账户授权"):
            self.verify(verifier=TruthySourceRegistry())


    def test_revocation_after_scope_lookup_is_rechecked_during_signature_verification(self):
        calls = []

        class RevokedBetweenChecks:
            def is_source_authorized(self, account_id, source_id):
                calls.append("scope")
                return account_id == "acct" and source_id == "broker-fixture"

            def verify(self, report):
                calls.append("verify")
                # Simulate the trust registry revoking the key after the
                # preliminary scope lookup but before cryptographic verification.
                return False

        with self.assertRaisesRegex(PermissionError, "身份/签名验证失败"):
            self.verify(verifier=RevokedBetweenChecks())
        self.assertEqual(calls, ["scope", "verify"])


if __name__ == "__main__":
    unittest.main()

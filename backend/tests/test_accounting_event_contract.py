import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from qiyun.accounting_event_contract import (
    AccountingEventEnvelope, DualApprovalEvidence,
    verify_dual_approval, verify_source_evidence,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
H = "a" * 64


def event(**changes):
    fields = dict(
        event_id="event-1", account_id="paper-account", event_type="CASH_DEPOSIT",
        source_namespace="bank-feed", source_event_id="bank-event-1",
        currency="CNY", effective_at=NOW - timedelta(minutes=1), created_at=NOW,
        source_payload=b'{"amount":"100.00"}', cash_delta=Decimal("100.00"),
        terms={"principal": "100.00", "fee": "0.00"},
    )
    fields.update(changes)
    return AccountingEventEnvelope(**fields)


def approval(approver, nonce, digest=H):
    return DualApprovalEvidence(
        approver_id=approver, request_sha256=digest,
        approved_at=NOW - timedelta(minutes=1), expires_at=NOW + timedelta(minutes=5),
        nonce=nonce, signature=b"signed",
    )


class AccountingEventEnvelopeTests(unittest.TestCase):
    def test_source_identity_and_canonical_digest_are_deterministic(self):
        first = event()
        second = event()
        self.assertEqual(first.idempotency_key, second.idempotency_key)
        self.assertEqual(first.canonical_payload_sha256, second.canonical_payload_sha256)
        self.assertEqual(len(first.source_payload_sha256), 64)

    def test_conflicting_source_payload_changes_canonical_digest(self):
        first = event()
        second = event(source_payload=b'{"amount":"101.00"}')
        self.assertEqual(first.idempotency_key, second.idempotency_key)
        self.assertNotEqual(first.canonical_payload_sha256, second.canonical_payload_sha256)

    def test_nested_terms_are_immutable_and_ratio_is_validated(self):
        terms = {"numerator": 2, "denominator": 1, "metadata": {"source": "exchange"}}
        item = event(event_type="SPLIT", cash_delta=Decimal("0"),
                     instrument="600000.SH", terms=terms)
        with self.assertRaises(TypeError):
            item.terms["numerator"] = 3
        with self.assertRaises(TypeError):
            item.terms["metadata"]["source"] = "tampered"
        with self.assertRaises(ValueError):
            event(event_type="SPLIT", cash_delta=Decimal("0"),
                  instrument="600000.SH", terms={"numerator": True, "denominator": 1})

    def test_cash_movement_terms_bind_exact_principal_fee_and_delta(self):
        withdrawal = event(
            event_type="CASH_WITHDRAWAL", cash_delta=Decimal("-102.50"),
            terms={"principal": "100.00", "fee": "2.50"},
        )
        self.assertEqual(withdrawal.cash_delta, Decimal("-102.50"))
        with self.assertRaisesRegex(ValueError, "does not match"):
            event(cash_delta=Decimal("99.99"))
        with self.assertRaisesRegex(ValueError, "fee cannot exceed"):
            event(cash_delta=Decimal("0"), terms={"principal": "1", "fee": "2"})

    def test_dividend_terms_reconcile_entitlement_gross_withholding_and_net(self):
        item = event(
            event_type="CASH_DIVIDEND", instrument="600000.SH",
            cash_delta=Decimal("20.00"),
            terms={"eligible_quantity": 100, "gross_per_share": "0.25",
                   "gross_amount": "25.00", "withholding_amount": "5.00",
                   "net_amount": "20.00"},
        )
        self.assertEqual(item.cash_delta, Decimal("20.00"))
        with self.assertRaisesRegex(ValueError, "do not reconcile"):
            event(
                event_type="CASH_DIVIDEND", instrument="600000.SH",
                cash_delta=Decimal("19.00"),
                terms={"eligible_quantity": 100, "gross_per_share": "0.25",
                       "gross_amount": "25.00", "withholding_amount": "5.00",
                       "net_amount": "20.00"},
            )
        with self.assertRaises(ValueError):
            event(event_type="CASH_DIVIDEND", instrument="600000.SH",
                  cash_delta=Decimal("20"), terms={})


    def test_dividend_all_withholding_can_reconcile_to_zero_net_cash(self):
        item = event(
            event_type="CASH_DIVIDEND", instrument="600000.SH",
            cash_delta=Decimal("0"),
            terms={"eligible_quantity": 100, "gross_per_share": "0.25",
                   "gross_amount": "25.00", "withholding_amount": "25.00",
                   "net_amount": "0.00"},
        )
        self.assertEqual(item.cash_delta, Decimal("0"))

    def test_cash_events_cannot_smuggle_position_changes(self):
        with self.assertRaisesRegex(ValueError, "cannot change instrument quantity"):
            event(instrument="600000.SH")
        with self.assertRaisesRegex(ValueError, "cannot change instrument quantity"):
            event(quantity_delta=100)

    def test_unsupported_action_types_are_not_accepted(self):
        for action in ("RIGHTS_SUBSCRIPTION", "MERGER_CONVERSION", "DELISTING_SETTLEMENT"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                event(event_type=action)

    def test_event_type_requires_a_supported_string(self):
        with self.assertRaises(ValueError):
            event(event_type=[])

    def test_event_rejects_unbounded_or_noncanonical_input(self):
        with self.assertRaises(ValueError):
            event(source_payload=b"x" * 1_000_001)
        with self.assertRaises(ValueError):
            event(currency="cny")
        with self.assertRaises(ValueError):
            event(event_id=" event-1")
        with self.assertRaises(ValueError):
            event(cash_delta=1.25)
        with self.assertRaises(ValueError):
            event(created_at=NOW.replace(tzinfo=None))

    def test_source_signature_requires_allowlisted_key_and_literal_true(self):
        item = event(source_signer_key_id="exchange-key-1", source_signature=b"sig")
        verifier = lambda key, payload, signature: key == "exchange-key-1" and signature == b"sig"
        self.assertTrue(verify_source_evidence(
            item, verifier=verifier, trusted_signer_key_ids=frozenset({"exchange-key-1"})
        ))
        self.assertFalse(verify_source_evidence(
            item, verifier=verifier, trusted_signer_key_ids=frozenset({"other-key"})
        ))
        self.assertFalse(verify_source_evidence(
            item, verifier=lambda *_: 1, trusted_signer_key_ids=frozenset({"exchange-key-1"})
        ))


class DualApprovalTests(unittest.TestCase):
    def test_requires_two_distinct_non_initiator_approvers(self):
        approvals = (approval("approver-a", "nonce-a"), approval("approver-b", "nonce-b"))
        self.assertTrue(verify_dual_approval(
            request_sha256=H, initiator_id="operator", approvals=approvals,
            now=NOW, verifier=lambda *_: True,
        ))
        self.assertFalse(verify_dual_approval(
            request_sha256=H, initiator_id="operator",
            approvals=(approval("approver-a", "nonce-a"), approval("approver-a", "nonce-b")),
            now=NOW, verifier=lambda *_: True,
        ))
        self.assertFalse(verify_dual_approval(
            request_sha256=H, initiator_id="approver-a",
            approvals=approvals, now=NOW, verifier=lambda *_: True,
        ))

    def test_approval_binds_exact_digest_expiry_nonce_and_signature(self):
        valid = (approval("approver-a", "nonce-a"), approval("approver-b", "nonce-b"))
        self.assertFalse(verify_dual_approval(
            request_sha256="b" * 64, initiator_id="operator", approvals=valid,
            now=NOW, verifier=lambda *_: True,
        ))
        expired = (approval("approver-a", "nonce-a"), DualApprovalEvidence(
            approver_id="approver-b", request_sha256=H,
            approved_at=NOW - timedelta(minutes=10), expires_at=NOW - timedelta(minutes=1),
            nonce="nonce-b", signature=b"signed",
        ))
        self.assertFalse(verify_dual_approval(
            request_sha256=H, initiator_id="operator", approvals=expired,
            now=NOW, verifier=lambda *_: True,
        ))
        self.assertFalse(verify_dual_approval(
            request_sha256=H, initiator_id="operator", approvals=valid,
            now=NOW, verifier=lambda *_: 1,
        ))

    def test_duplicate_nonce_is_rejected(self):
        approvals = (approval("approver-a", "same"), approval("approver-b", "same"))
        self.assertFalse(verify_dual_approval(
            request_sha256=H, initiator_id="operator", approvals=approvals,
            now=NOW, verifier=lambda *_: True,
        ))


if __name__ == "__main__":
    unittest.main()

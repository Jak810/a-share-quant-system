"""Research admission identity and timeout hardening regression tests."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from qiyun.research_governance import (
    ResearchAdmissionApproval, ResearchAdmissionLedger, ResearchCandidate,
    ResearchAdmissionLedger as Ledger,
)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
H1, H2 = "a" * 64, "b" * 64


def valid_candidate(**changes):
    values = dict(
        candidate_id="candidate-1", version="1.0", artifact_sha256=H1,
        evidence_sha256=H2, p_value=0.01, oos_sharpe=1.0, max_drawdown=0.1,
        observations=100, pbo=0.1, point_in_time=True, survivorship_free=True,
        includes_delisted=True, nested_walk_forward_passed=True,
        embargo_passed=True, cost_stress_passed=True,
    )
    values.update(changes)
    return ResearchCandidate(**values)


class ResearchAdmissionHardeningTests(unittest.TestCase):
    def test_candidate_and_version_identifiers_must_be_canonical(self):
        for field, value in (
            ("candidate_id", " candidate-1"),
            ("candidate_id", "candidate-1\n"),
            ("version", "1.0 "),
            ("version", "1.0\x00"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                valid_candidate(**{field: value})

    def test_admission_timeout_must_be_finite_positive_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "research.sqlite3"
            for timeout in (True, False, 0, -1, float("nan"), float("inf"), -float("inf"), 10 ** 1000, "10"):
                with self.subTest(timeout=timeout), self.assertRaisesRegex(ValueError, "有限正数"):
                    ResearchAdmissionLedger(db, verifier=lambda **kwargs: True, timeout=timeout)

    def test_approver_ids_and_nonces_reject_padding_and_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = ResearchAdmissionLedger(Path(tmp) / "research.sqlite3",
                                             verifier=lambda **kwargs: True)
            for approver, nonce in ((" person-a", "nonce-a"), ("person-a\n", "nonce-a"),
                                    ("person-a", " nonce-a"), ("person-a", "nonce-a\x00")):
                approvals = (
                    ResearchAdmissionApproval(approver, "RESEARCH_APPROVER", nonce,
                                              NOW - timedelta(minutes=1), NOW + timedelta(minutes=5), "sig"),
                    ResearchAdmissionApproval("person-b", "RISK_APPROVER", "nonce-b",
                                              NOW - timedelta(minutes=1), NOW + timedelta(minutes=5), "sig"),
                )
                # A fully eligible ranking is unnecessary: malformed approval
                # identity is rejected before any admission write.
                from qiyun.research_governance import RankedCandidate
                ranking = RankedCandidate("candidate-1", 0.01, 0.1, 1.0, True, (), 1, False)
                with self.subTest(approver=approver, nonce=nonce), self.assertRaises(PermissionError):
                    ledger.admit(valid_candidate(), approvals, now=NOW, ranking=ranking)


if __name__ == "__main__":
    unittest.main()

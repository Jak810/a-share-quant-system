import unittest
from datetime import datetime, timedelta, timezone

from qiyun.research import CandidateInput, FactorEvidence, review_candidate

UTC = timezone.utc
NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


def candidate(*, as_of=None, observed_at=None):
    as_of = as_of or NOW - timedelta(minutes=10)
    observed_at = observed_at or NOW - timedelta(minutes=20)
    evidence = (FactorEvidence(
        factor="momentum", value=0.8, weight=1.0, source="vendor:snapshot",
        observed_at=observed_at, batch_id="batch-001",
        rationale="point-in-time normalized momentum factor",
    ),)
    return CandidateInput(
        code="600000.SH", as_of=as_of, evidence=evidence,
        invalidation="close below 20-day moving average",
    )


class ResearchTemporalGovernanceTests(unittest.TestCase):
    def test_evidence_after_candidate_as_of_is_vetoed_even_if_not_future_now(self):
        item = candidate(
            as_of=NOW - timedelta(hours=1),
            observed_at=NOW - timedelta(minutes=10),
        )
        result = review_candidate(item, NOW)
        self.assertEqual(result.status, "veto")
        self.assertTrue(any("前视偏差" in reason for reason in result.opinions[1].reasons))

    def test_candidate_as_of_after_review_time_is_vetoed(self):
        item = candidate(as_of=NOW + timedelta(seconds=1))
        result = review_candidate(item, NOW)
        self.assertEqual(result.status, "veto")
        self.assertTrue(any("未来时点" in reason for reason in result.opinions[1].reasons))

    def test_exact_as_of_evidence_is_allowed_by_temporal_boundary(self):
        as_of = NOW - timedelta(minutes=10)
        item = candidate(as_of=as_of, observed_at=as_of)
        result = review_candidate(item, NOW)
        self.assertNotEqual(result.status, "veto")

    def test_candidate_rejects_mutable_or_untyped_evidence(self):
        valid = candidate()
        with self.assertRaisesRegex(ValueError, "evidence必须"):
            CandidateInput(
                code=valid.code, as_of=valid.as_of,
                evidence=[valid.evidence[0]], invalidation=valid.invalidation,
            )
        with self.assertRaisesRegex(ValueError, "already_held"):
            CandidateInput(
                code=valid.code, as_of=valid.as_of, evidence=valid.evidence,
                invalidation=valid.invalidation, already_held=1,
            )

    def test_review_threshold_rejects_boolean_and_nan(self):
        import math
        item = candidate()
        with self.assertRaisesRegex(ValueError, "min_score"):
            review_candidate(item, NOW, min_score=True)
        with self.assertRaisesRegex(ValueError, "min_score"):
            review_candidate(item, NOW, min_score=math.nan)

    def test_boolean_factor_value_and_weight_are_rejected(self):
        base = dict(
            factor="momentum", source="vendor:snapshot", observed_at=NOW,
            batch_id="batch-001", rationale="valid source evidence",
        )
        with self.assertRaisesRegex(ValueError, "因子值"):
            FactorEvidence(value=True, weight=1.0, **base)
        with self.assertRaisesRegex(ValueError, "因子权重"):
            FactorEvidence(value=0.5, weight=True, **base)

    def test_invalid_max_age_is_fail_closed(self):
        item = candidate()
        from qiyun.research import skeptic_review
        opinion = skeptic_review(item, NOW, max_age_seconds=True)
        self.assertEqual(opinion.verdict, "veto")
        self.assertTrue(any("最大有效期" in reason for reason in opinion.reasons))


if __name__ == "__main__":
    unittest.main()

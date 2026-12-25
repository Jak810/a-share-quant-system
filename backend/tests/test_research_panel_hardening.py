"""Typed evidence and fail-closed gate tests for research review dossiers."""
import unittest

from qiyun.research_panel import ResearchDossier, review_research_dossier


class ResearchPanelHardeningTests(unittest.TestCase):
    def dossier(self, **changes):
        fields = dict(
            candidate_id="candidate-1",
            evidence_refs=("paper:1", "dataset:1"),
            dataset_point_in_time=True,
            survivorship_free=True,
            out_of_sample_sharpe=0.8,
            max_drawdown=0.12,
            fold_count=5,
            cost_stress_passed=True,
            no_lookahead=True,
            multiple_testing_controlled=True,
            reproducible=True,
            ashare_constraints={
                key: True for key in (
                    "t_plus_one", "price_limits", "suspensions", "fees",
                    "slippage", "liquidity", "etf_lookthrough", "account_permissions",
                )
            },
        )
        fields.update(changes)
        return ResearchDossier(**fields)

    def test_all_research_gate_flags_require_literal_booleans(self):
        for field in (
            "dataset_point_in_time", "survivorship_free", "cost_stress_passed",
            "no_lookahead", "multiple_testing_controlled", "reproducible",
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "必须为bool"):
                self.dossier(**{field: "yes"})

    def test_metrics_reject_boolean_nonfinite_and_overflowing_values(self):
        for field, value in (
            ("out_of_sample_sharpe", True),
            ("out_of_sample_sharpe", float("nan")),
            ("max_drawdown", False),
            ("max_drawdown", 10 ** 1000),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.dossier(**{field: value})

    def test_evidence_references_must_be_unique_and_canonical(self):
        for refs in (
            ("paper:1", "paper:1"),
            ("paper:1", " dataset:1"),
            ("paper:1", "dataset:\n1"),
        ):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                self.dossier(evidence_refs=refs)

    def test_candidate_identity_rejects_control_characters_and_padding(self):
        for value in (" candidate-1", "candidate-1\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.dossier(candidate_id=value)

    def test_review_requires_a_validated_dossier_instance(self):
        with self.assertRaises(TypeError):
            review_research_dossier({"candidate_id": "candidate-1"})

    def test_nested_constraint_mapping_is_snapshotted_and_immutable(self):
        source = {
            key: True for key in (
                "t_plus_one", "price_limits", "suspensions", "fees",
                "slippage", "liquidity", "etf_lookthrough", "account_permissions",
            )
        }
        dossier = self.dossier(ashare_constraints=source)
        source["t_plus_one"] = False
        self.assertTrue(review_research_dossier(dossier).opinions[2].verdict == "support")
        with self.assertRaises(TypeError):
            dossier.ashare_constraints["t_plus_one"] = False

    def test_valid_dossier_still_requires_human_review(self):
        result = review_research_dossier(self.dossier())
        self.assertEqual(result.status, "RESEARCH_REVIEW_REQUIRED")
        self.assertFalse(result.executable)


if __name__ == "__main__":
    unittest.main()

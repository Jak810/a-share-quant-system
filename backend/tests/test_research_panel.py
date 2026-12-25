import unittest
from qiyun.research_panel import ResearchDossier, review_research_dossier

class ResearchPanelTests(unittest.TestCase):
    def dossier(self, **changes):
        fields = dict(candidate_id='alg-1', evidence_refs=('paper:1', 'dataset:1'),
          dataset_point_in_time=True, survivorship_free=True, out_of_sample_sharpe=0.8,
          max_drawdown=0.12, fold_count=5, cost_stress_passed=True, no_lookahead=True,
          multiple_testing_controlled=True, reproducible=True,
          ashare_constraints={k: True for k in ('t_plus_one','price_limits','suspensions','fees','slippage','liquidity','etf_lookthrough','account_permissions')})
        fields.update(changes)
        return ResearchDossier(**fields)
    def test_clean_dossier_requires_human_review_and_never_executable(self):
        result = review_research_dossier(self.dossier())
        self.assertEqual(result.status, 'RESEARCH_REVIEW_REQUIRED')
        self.assertFalse(result.executable)
        self.assertEqual(len(result.opinions), 4)
    def test_any_role_veto_dominates(self):
        constraints = dict(self.dossier().ashare_constraints); constraints['t_plus_one'] = False
        result = review_research_dossier(self.dossier(ashare_constraints=constraints))
        self.assertEqual(result.status, 'REJECTED')
        self.assertEqual(result.opinions[2].verdict, 'veto')
    def test_invalid_constraint_schema_rejected(self):
        with self.assertRaises(ValueError):
            self.dossier(ashare_constraints={'t_plus_one': True})

if __name__ == '__main__': unittest.main()

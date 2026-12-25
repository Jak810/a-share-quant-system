import sys
import unittest
from pathlib import Path
from decimal import Decimal
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.allocation import AllocationCandidate, allocate_capital
from qiyun.models import Account, Position, RiskConfig
from qiyun.portfolio import CorrelationPair


class AllocationTests(unittest.TestCase):
    def test_allocates_by_score_with_risk_and_cash_caps(self):
        account = Account(1_000_000, 500_000)
        candidates = [AllocationCandidate("A", 90, 10, 9, "科技"), AllocationCandidate("B", 80, 20, 18, "消费")]
        plan = allocate_capital(account, candidates)
        self.assertTrue(plan.valid)
        self.assertEqual([x.code for x in plan.lines], ["A", "B"])
        self.assertLessEqual(sum(x.estimated_risk for x in plan.lines), 40_000)
        self.assertLessEqual(plan.planned_value, 500_000)

    def test_risk_sizing_includes_default_fee_and_slippage_budget(self):
        account = Account(1_000_000, 1_000_000)
        plan = allocate_capital(
            account, [AllocationCandidate("A", 99, 10, 9, "科技")])
        self.assertTrue(plan.lines)
        self.assertLessEqual(plan.lines[0].estimated_risk, 20_000)
        self.assertAlmostEqual(
            plan.lines[0].estimated_risk,
            plan.lines[0].shares * (1 + 10 * (0.0003 + 0.001)),
        )

    def test_single_name_cap_is_enforced(self):
        plan = allocate_capital(Account(1_000_000, 1_000_000), [AllocationCandidate("A", 99, 10, 9.5, "科技")])
        self.assertEqual(plan.lines[0].estimated_value, 250_000)

    def test_total_exposure_cap_includes_existing_positions(self):
        account = Account(1_000_000, 300_000, (Position("OLD", 2000, 100, 100),))
        plan = allocate_capital(account, [AllocationCandidate("NEW", 90, 10, 9.6, "科技")], config=RiskConfig(max_single_name=.25))
        self.assertEqual(plan.planned_value, 250_000)
        self.assertAlmostEqual(plan.projected_total_exposure, .45)

    def test_existing_symbol_is_not_added_again(self):
        account = Account(1_000_000, 900_000, (Position("A", 1000, 10, 10),))
        plan = allocate_capital(account, [AllocationCandidate("A", 90, 10, 9, "科技")])
        self.assertEqual(plan.lines, ())
        self.assertTrue(any("已有持仓" in x for x in plan.rejected))

    def test_high_correlation_halves_trade_risk_budget(self):
        account = Account(1_000_000, 900_000, (Position("OLD", 1000, 10, 10),))
        corr = CorrelationPair("OLD", "NEW", 30, .9)
        plan = allocate_capital(account, [AllocationCandidate("NEW", 90, 10, 9, "科技")], correlations=[corr])
        self.assertEqual(plan.lines[0].shares, 9800)
        self.assertTrue(any("折半" in w for w in plan.lines[0].warnings))

    def test_correlation_between_new_allocations_is_applied(self):
        account = Account(1_000_000, 900_000)
        candidates = [AllocationCandidate("A", 99, 10, 9, "科技"), AllocationCandidate("B", 90, 10, 9, "科技")]
        corr = CorrelationPair("A", "B", 30, .9)
        plan = allocate_capital(account, candidates, correlations=[corr])
        self.assertEqual([line.shares for line in plan.lines], [19700, 9800])
        self.assertTrue(any("高相关" in warning for warning in plan.lines[1].warnings))

    def test_sector_limit_and_unknown_sector(self):
        account = Account(1_000_000, 800_000, (Position("OLD", 20000, 10, 10),))
        plan = allocate_capital(account, [AllocationCandidate("NEW", 90, 10, 9, None)], sector_by_code={"OLD": "科技"}, max_sector_exposure=.3)
        self.assertFalse(plan.lines)
        self.assertTrue(any("行业未知" in x for x in plan.rejected))

    def test_sector_cap_limits_allocation(self):
        account = Account(1_000_000, 1_000_000, ())
        plan = allocate_capital(account, [AllocationCandidate("A", 90, 10, 9, "科技")], max_sector_exposure=.2)
        self.assertEqual(plan.planned_value, 197_000)

    def test_decimal_thresholds_do_not_leak_type_errors(self):
        account = Account(1_000_000, 1_000_000, ())
        plan = allocate_capital(
            account, [AllocationCandidate("A", 90, 10, 9, "科技")],
            max_sector_exposure=Decimal("0.2"),
            high_correlation_threshold=Decimal("0.8"),
        )
        self.assertEqual(plan.planned_value, 197_000)

    def test_large_finite_account_values_are_not_rejected_by_tolerance_overflow(self):
        plan = allocate_capital(Account(1.7e308, 1.7e308), [])
        self.assertTrue(plan.valid)

    def test_invalid_stop_is_rejected(self):
        plan = allocate_capital(Account(1_000_000, 500_000), [AllocationCandidate("A", 90, 10, 10, "科技")])
        self.assertFalse(plan.lines)
        self.assertTrue(plan.rejected)

    def test_invalid_candidate_types_and_values_are_rejected(self):
        account = Account(1_000_000, 500_000)
        plan = allocate_capital(account, [None, AllocationCandidate("A", None, 10, 9, "科技")])
        self.assertTrue(plan.valid)
        self.assertFalse(plan.lines)
        self.assertEqual(len(plan.rejected), 2)

    def test_existing_overexposure_blocks(self):
        account = Account(1_000_000, 400_000, (Position("OLD", 6000, 100, 100),))
        plan = allocate_capital(account, [AllocationCandidate("NEW", 90, 10, 9, "科技")])
        self.assertFalse(plan.valid)
        self.assertFalse(plan.lines)

    def test_zero_cash_is_safe(self):
        plan = allocate_capital(Account(1_000_000, 0), [AllocationCandidate("A", 90, 10, 9, "科技")])
        self.assertEqual(plan.lines, ())
        self.assertTrue(plan.valid)


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.portfolio_allocation import AllocationCandidate, allocate_ranked_weights


class PortfolioAllocationTests(unittest.TestCase):
    def test_name_and_industry_caps_are_respected(self):
        candidates = [
            AllocationCandidate("A", "bank", 10),
            AllocationCandidate("B", "bank", 9),
            AllocationCandidate("C", "tech", 8),
            AllocationCandidate("D", "tech", 7),
            AllocationCandidate("E", "health", 6),
        ]
        result = allocate_ranked_weights(
            candidates, max_positions=5, target_exposure=0.9,
            max_single_weight=0.3, max_industry_weight=0.35,
        )
        by_code = {item.code: item.weight for item in result}
        self.assertLessEqual(max(by_code.values()), 0.3)
        for industry in {"bank", "tech", "health"}:
            total = sum(item.weight for item in result if item.industry == industry)
            self.assertLessEqual(total, 0.35 + 1e-12)
        self.assertLessEqual(sum(by_code.values()), 0.9 + 1e-12)

    def test_deterministic_top_k_and_cash_remainder(self):
        candidates = [
            AllocationCandidate("C", "one", 3),
            AllocationCandidate("A", "one", 5),
            AllocationCandidate("B", "two", 4),
            AllocationCandidate("D", "three", 0),
        ]
        result = allocate_ranked_weights(
            candidates, max_positions=2, target_exposure=0.8,
            max_single_weight=0.2, max_industry_weight=0.3,
        )
        self.assertEqual([item.code for item in result], ["A", "B"])
        self.assertAlmostEqual(sum(item.weight for item in result), 0.3)

    def test_duplicate_codes_and_invalid_scores_rejected(self):
        with self.assertRaises(ValueError):
            allocate_ranked_weights([
                AllocationCandidate("A", "one", 1),
                AllocationCandidate("A", "two", 2),
            ])
        with self.assertRaises(ValueError):
            allocate_ranked_weights([AllocationCandidate("A", "one", float("nan"))])

    def test_empty_or_nonpositive_candidates_keep_cash(self):
        self.assertEqual(allocate_ranked_weights([]), ())
        self.assertEqual(
            allocate_ranked_weights([AllocationCandidate("A", "one", 0)]), ()
        )


if __name__ == "__main__":
    unittest.main()

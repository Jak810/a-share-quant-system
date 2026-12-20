import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.structure import confirmed_pivots

class StructureTests(unittest.TestCase):
    def test_pivot_only_visible_after_right_confirmation_bar(self):
        bars = [{"high": 2, "low": 1}, {"high": 5, "low": 2},
                {"high": 3, "low": 1.5}]
        p = confirmed_pivots(bars, 1, 1)
        high = next(x for x in p if x.kind == "HIGH")
        self.assertEqual(high.pivot_index, 1)
        self.assertEqual(high.confirmed_at, 2)

    def test_equal_high_is_not_duplicate_pivot(self):
        bars = [{"high": 2, "low": 1}, {"high": 5, "low": 2},
                {"high": 5, "low": 1.5}]
        p = confirmed_pivots(bars)
        self.assertFalse(any(x.kind == "HIGH" for x in p))

    def test_invalid_window_rejected(self):
        with self.assertRaises(ValueError): confirmed_pivots([], 0, 1)

if __name__ == '__main__': unittest.main()

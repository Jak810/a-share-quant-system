import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.strategy import build_plan, StrategyInputError


def sample_bars(n=70):
    out=[]
    for i in range(n):
        c=10 + i*0.01
        out.append({"open":c, "high":c+0.2, "low":c-0.2, "close":c+0.05, "volume":10000})
    return out

class StrategyTests(unittest.TestCase):
    def test_plan_excludes_current_bar_from_structure(self):
        bars=sample_bars()
        bars[-1]["low"] = 1.0
        p=build_plan("600000", bars, 10.8)
        self.assertGreater(p.structural_low20, 1.0)

    def test_immediate_candidate_never_actionable(self):
        p=build_plan("600000", sample_bars(), 10.8)
        self.assertEqual(p.entries[2].kind, "immediate")
        self.assertFalse(p.entries[2].actionable)

    def test_insufficient_history_rejected(self):
        with self.assertRaises(StrategyInputError):
            build_plan("600000", sample_bars(30), 10.3)

    def test_bad_ohlc_rejected(self):
        bars=sample_bars()
        bars[10]["high"] = bars[10]["low"] - 1
        with self.assertRaises(StrategyInputError):
            build_plan("600000", bars, 10.8)

    def test_non_finite_ohlc_and_price_rejected(self):
        bars=sample_bars()
        bars[10]["open"] = float("nan")
        with self.assertRaises(StrategyInputError):
            build_plan("600000", bars, 10.8)
        with self.assertRaises(StrategyInputError):
            build_plan("600000", sample_bars(), float("nan"))

    def test_invalid_price_conversion_uses_strategy_input_error(self):
        for price in (None, "not-a-price"):
            with self.subTest(price=price), self.assertRaises(StrategyInputError):
                build_plan("600000", sample_bars(), price)

    def test_boolean_ohlc_and_price_are_rejected(self):
        bars=sample_bars()
        bars[10]["open"] = True
        with self.assertRaises(StrategyInputError):
            build_plan("600000", bars, 10.8)
        with self.assertRaises(StrategyInputError):
            build_plan("600000", sample_bars(), True)
        with self.assertRaises(StrategyInputError):
            build_plan("600000", None, 10.8)
        bars=sample_bars()
        bars[10]["close"] = "10.8"
        with self.assertRaises(StrategyInputError):
            build_plan("600000", bars, 10.8)
        with self.assertRaises(StrategyInputError):
            build_plan("600000", sample_bars(), "10.8")

    def test_extreme_finite_ohlc_cannot_overflow_calculations(self):
        bars=[{"open":1.5e308,"high":1.7e308,"low":1e308,
               "close":1.6e308,"volume":10000} for _ in range(70)]
        with self.assertRaises(StrategyInputError):
            build_plan("600000", bars, 1.65e308)

    def test_stop_distance_warning_disables_limit_entries(self):
        bars=sample_bars()
        p=build_plan("600000", bars, 12.0, max_stop_pct=0.01)
        self.assertTrue(p.warnings)
        self.assertFalse(p.entries[0].actionable)
        self.assertFalse(p.entries[1].actionable)

if __name__ == '__main__': unittest.main()

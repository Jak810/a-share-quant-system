import unittest
from qiyun.risk_regime import assess_market_risk

class RiskRegimeTests(unittest.TestCase):
    def test_risk_on_with_broad_strength_is_capped(self):
        x = assess_market_risk('risk_on', .01, {'valid_count': 3000, 'advance_ratio': .8, 'limit_down': 0})
        self.assertEqual(x.risk_multiplier, .75)
        self.assertTrue(x.data_sufficient)

    def test_weak_breadth_cuts_risk(self):
        x = assess_market_risk('risk_on', .01, {'valid_count': 3000, 'advance_ratio': .1, 'limit_down': 0})
        self.assertEqual(x.risk_multiplier, .25)

    def test_limit_down_pressure_stops_risk(self):
        x = assess_market_risk('risk_on', .01, {'valid_count': 2000, 'advance_ratio': .4, 'limit_down': 20})
        self.assertEqual(x.risk_multiplier, 0)
        self.assertEqual(x.label, 'extreme_risk')

    def test_high_volatility_stops_risk(self):
        x = assess_market_risk('risk_on', .05)
        self.assertEqual(x.risk_multiplier, 0)
        self.assertEqual(x.label, 'extreme_risk')

    def test_elevated_volatility_halves_budget(self):
        x = assess_market_risk('risk_on', .04)
        self.assertEqual(x.risk_multiplier, .5)

    def test_small_sample_is_not_market_confirmation(self):
        x = assess_market_risk('risk_on', .01, {'valid_count': 99, 'advance_ratio': .1, 'limit_down': 50})
        self.assertEqual(x.risk_multiplier, 1)
        self.assertFalse(x.data_sufficient)

    def test_risk_off_cannot_be_overridden_by_breadth(self):
        x = assess_market_risk('risk_off', .01, {'valid_count': 3000, 'advance_ratio': .9, 'limit_down': 0})
        self.assertEqual(x.risk_multiplier, 0)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError): assess_market_risk('unknown', .01)
        with self.assertRaises(ValueError): assess_market_risk('risk_on', -.1)
        with self.assertRaises(ValueError): assess_market_risk('risk_on', .01, {'valid_count': 1, 'advance_ratio': 2, 'limit_down': 0})

    def test_non_finite_and_boolean_volatility_rejected(self):
        for value in (float('inf'), float('-inf'), float('nan'), True, False):
            with self.subTest(value=value), self.assertRaises(ValueError):
                assess_market_risk('risk_on', value)

    def test_invalid_breadth_counts_and_ratios_rejected(self):
        invalid = (
            {'valid_count': True, 'advance_ratio': .5, 'limit_down': 0},
            {'valid_count': 1000.5, 'advance_ratio': .5, 'limit_down': 0},
            {'valid_count': 1000, 'advance_ratio': float('nan'), 'limit_down': 0},
            {'valid_count': 1000, 'advance_ratio': True, 'limit_down': 0},
            {'valid_count': 1000, 'advance_ratio': .5, 'limit_down': 1.5},
            {'valid_count': 1000, 'advance_ratio': .5, 'limit_down': True},
            {'valid_count': 1000, 'advance_ratio': .5, 'limit_down': 1001},
        )
        for breadth in invalid:
            with self.subTest(breadth=breadth), self.assertRaises(ValueError):
                assess_market_risk('risk_on', .01, breadth)

    def test_minimum_breadth_sample_threshold_must_be_positive_integer(self):
        for value in (0, -1, 1.5, True, float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                assess_market_risk('risk_on', .01, min_breadth_samples=value)

    def test_non_string_benchmark_label_rejected_cleanly(self):
        for value in (None, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                assess_market_risk(value, .01)

if __name__ == '__main__': unittest.main()

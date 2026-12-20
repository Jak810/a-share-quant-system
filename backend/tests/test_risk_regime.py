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

if __name__ == '__main__': unittest.main()

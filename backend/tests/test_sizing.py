import unittest

from qiyun.backtest import FeeSchedule
from qiyun.models import RiskConfig
from qiyun.sizing import size_long_quantity


class SizingTests(unittest.TestCase):
    def test_rejects_invalid_stop_and_returns_zero_when_cash_cannot_buy_one_lot(self):
        fees = FeeSchedule(0.001, 5, 0.0005, 0)
        with self.assertRaises(ValueError):
            size_long_quantity(
                cash=100000, equity=100000, price=10, stop_distance_pct=0,
                fees=fees, risk_config=RiskConfig(),
            )
        self.assertEqual(size_long_quantity(
            cash=50, equity=100000, price=10, stop_distance_pct=0.05,
            fees=fees, risk_config=RiskConfig(),
        ), 0)

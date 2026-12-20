import sys, unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.orderflow import TradeTick, analyze_trade_flow

class OrderFlowTests(unittest.TestCase):
    def setUp(self):
        t = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
        self.ticks = [TradeTick(t, 10, 40000, "BUY", "vendor-A"),
                      TradeTick(t+timedelta(seconds=1), 9.99, 20000, "SELL", "vendor-A"),
                      TradeTick(t+timedelta(seconds=2), 10, 5000, "UNKNOWN", "vendor-A")]

    def test_unknown_side_not_guessed(self):
        r = analyze_trade_flow(self.ticks)
        self.assertEqual(r.buy_volume, 40000)
        self.assertEqual(r.sell_volume, 20000)
        self.assertEqual(r.unknown_volume, 5000)
        self.assertAlmostEqual(r.signed_imbalance, 1/3, places=6)
        self.assertEqual(r.data_type, "L3_TRADE_TAPE")

    def test_large_trade_threshold_is_shares(self):
        r = analyze_trade_flow(self.ticks, 30000)
        self.assertEqual(r.large_buy_volume, 40000)
        self.assertEqual(r.large_sell_volume, 0)

    def test_reject_naive_timestamp(self):
        bad = [TradeTick(datetime(2026,1,5,10), 10, 100, "BUY", "x")]
        with self.assertRaises(ValueError): analyze_trade_flow(bad)

    def test_reject_out_of_order(self):
        with self.assertRaises(ValueError): analyze_trade_flow(list(reversed(self.ticks)))

    def test_reject_mixed_sources(self):
        from dataclasses import replace
        mixed = self.ticks + [replace(self.ticks[-1], source="vendor-B")]
        with self.assertRaises(ValueError): analyze_trade_flow(mixed)

if __name__ == '__main__': unittest.main()

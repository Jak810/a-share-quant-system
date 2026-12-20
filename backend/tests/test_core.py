import sys, unittest
from pathlib import Path
from datetime import datetime
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.models import Account, Position, RiskConfig, Market
from qiyun.risk import RiskEngine
from qiyun.market import session_of, price_limit_pct
from qiyun.validation import walk_forward_splits, assert_no_future_leakage

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.account = Account(1_000_000, 600_000, (), day_pnl=0, peak_asset=1_000_000)
    def test_unknown_cash_blocks(self):
        a = Account(1_000_000, None, (), day_pnl=0, peak_asset=1_000_000)
        self.assertFalse(RiskEngine().evaluate_buy(a, '600000', 10, 9, authorization='paper').allowed)
    def test_stale_data_blocks(self):
        self.assertFalse(RiskEngine().evaluate_buy(self.account, '600000', 10, 9, quote_fresh=False).allowed)
    def test_existing_position_blocks(self):
        a = Account(1_000_000, 600_000, (Position('600000',100,9,9.5),), day_pnl=0, peak_asset=1_000_000)
        self.assertFalse(RiskEngine().evaluate_buy(a, '600000', 10, 9).allowed)
    def test_position_without_market_quote_blocks(self):
        a = Account(1_000_000, 600_000, (Position('600001',100,9,None),), day_pnl=0, peak_asset=1_000_000)
        self.assertIn('现价', RiskEngine().evaluate_buy(a,'600000',10,9).reason)
    def test_account_double_count_blocks(self):
        a = Account(1_000_000, 900_000, (Position('600001',10000,9,20),), day_pnl=0, peak_asset=1_000_000)
        self.assertIn('口径', RiskEngine().evaluate_buy(a,'600000',10,9).reason)
    def test_daily_loss_circuit_breaker(self):
        a = Account(1_000_000,600_000,(),day_pnl=-31_000,peak_asset=1_000_000)
        self.assertIn('熔断', RiskEngine().evaluate_buy(a,'600000',10,9).reason)
    def test_drawdown_circuit_breaker(self):
        a = Account(800_000,600_000,(),day_pnl=0,peak_asset=1_000_000)
        self.assertIn('回撤', RiskEngine().evaluate_buy(a,'600000',10,9).reason)
    def test_valid_order_is_lot_rounded(self):
        d = RiskEngine().evaluate_buy(self.account,'600000',10,9)
        self.assertTrue(d.allowed); self.assertEqual(d.shares % 100,0)
    def test_non_finite_account_values_and_position_cost_block(self):
        bad_accounts = (
            Account(1_000_000, 600_000, (), day_pnl=float("nan"), peak_asset=1_000_000),
            Account(1_000_000, 600_000, (Position("600001", 100, float("nan"), 10),),
                    day_pnl=0, peak_asset=1_000_000),
        )
        for account in bad_accounts:
            with self.subTest(account=account):
                self.assertFalse(RiskEngine().evaluate_buy(account, "600000", 10, 9).allowed)
    def test_guarded_auto_is_denied_by_bottom_risk_gate(self):
        result = RiskEngine().evaluate_buy(self.account, "600000", 10, 9, authorization="guarded_auto")
        self.assertFalse(result.allowed)
    def test_non_finite_risk_config_is_rejected(self):
        with self.assertRaises(ValueError):
            RiskConfig(max_daily_loss=float("nan"))
    def test_market_sessions(self):
        self.assertEqual(session_of(datetime(2026,12,21,9,20)), 'opening_auction')
        self.assertEqual(session_of(datetime(2026,12,21,12,0)), 'lunch_break')
        self.assertEqual(session_of(datetime(2026,12,21,14,58)), 'closing_auction')
    def test_special_listing_limit_unknown(self):
        self.assertIsNone(price_limit_pct(Market.SSE,'main',listing_day=2))
    def test_walk_forward_disjoint(self):
        ss=walk_forward_splits(100,50,10,10)
        self.assertTrue(ss); self.assertLess(ss[0].train_end, ss[0].test_end)
        assert_no_future_leakage(list(range(50)),list(range(50,60)))
    def test_leakage_detected(self):
        with self.assertRaises(ValueError): assert_no_future_leakage([0,1,5],[5,6])

if __name__ == '__main__': unittest.main()

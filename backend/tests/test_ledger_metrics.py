import unittest
from datetime import datetime, timezone, timedelta
from qiyun.ledger import Fill, PaperLedger, Side
from qiyun.strategy_metrics import StrategyScorecard, propose_weight

TZ = timezone(timedelta(hours=8))
def fill(tid, side, qty, price, fees, day):
    return Fill(tid, "600000.SH", side, qty, price, fees,
                datetime(2026, 12, day, 10, 0, tzinfo=TZ), "paper_test")

class LedgerTests(unittest.TestCase):
    def test_buy_debits_cash_and_fee_in_cost_basis(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        self.assertAlmostEqual(ledger.cash, 98995)
        self.assertAlmostEqual(ledger.lots[0].unit_cost, 10.05)

    def test_t_plus_one_blocks_same_day_sale(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        with self.assertRaisesRegex(ValueError, r"T\+1"):
            ledger.apply(fill("s1", Side.SELL, 100, 11, 5, 1))

    def test_next_day_sale_realized_pnl_and_cash(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 200, 10, 5, 1))
        pnl = ledger.apply(fill("s1", Side.SELL, 100, 11, 5, 2))
        self.assertAlmostEqual(pnl, 92.5)
        snap = ledger.snapshot({"600000.SH": 11})
        self.assertEqual(snap.positions["600000.SH"], 100)
        self.assertAlmostEqual(snap.realized_pnl, 92.5)

    def test_duplicate_fill_rejected(self):
        ledger = PaperLedger(100000)
        f = fill("b1", Side.BUY, 100, 10, 5, 1)
        ledger.apply(f)
        with self.assertRaisesRegex(ValueError, "重复"):
            ledger.apply(f)

    def test_insufficient_cash_rejected_without_mutation(self):
        ledger = PaperLedger(1000)
        with self.assertRaisesRegex(ValueError, "现金不足"):
            ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        self.assertEqual(ledger.cash, 1000)
        self.assertEqual(ledger.quantity("600000.SH"), 0)

    def test_missing_mark_rejected(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        with self.assertRaisesRegex(ValueError, "缺少有效持仓估值"):
            ledger.snapshot({})

    def test_non_finite_fill_and_valuation_are_rejected(self):
        with self.assertRaises(ValueError):
            fill("bad", Side.BUY, 100, float("nan"), 0, 1)
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        with self.assertRaisesRegex(ValueError, "缺少有效持仓估值"):
            ledger.snapshot({"600000.SH": float("inf")})

class StrategyMetricsTests(unittest.TestCase):
    def test_insufficient_sample_keeps_weight(self):
        s = StrategyScorecard("trend", 10, 8, 100, 20, 80, 0.02)
        p = propose_weight(s, 0.3)
        self.assertEqual(p.proposed_weight, 0.3)
        self.assertIn("样本不足", p.reason)

    def test_good_scorecard_only_proposes_bounded_research_change(self):
        s = StrategyScorecard("trend", 50, 30, 300, 150, 150, 0.08)
        p = propose_weight(s, 0.3)
        self.assertEqual(p.proposed_weight, 0.35)
        self.assertIn("pending_validation", p.status)

    def test_bad_scorecard_proposes_trim_not_live_change(self):
        s = StrategyScorecard("mean_revert", 40, 15, 100, 180, -80, 0.18)
        p = propose_weight(s, 0.2)
        self.assertAlmostEqual(p.proposed_weight, 0.15)
        self.assertEqual(p.status, "research_only_pending_validation_and_human_approval")

if __name__ == "__main__":
    unittest.main()

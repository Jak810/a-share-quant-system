import unittest
from datetime import datetime, timezone, timedelta
from math import isfinite
from unittest.mock import patch
from qiyun.ledger import Fill, PaperLedger, Side
from qiyun.strategy_metrics import StrategyScorecard, propose_weight

TZ = timezone(timedelta(hours=8))
def fill(tid, side, qty, price, fees, day):
    return Fill(tid, "600000.SH", side, qty, price, fees,
                datetime(2026, 12, day, 10, 0, tzinfo=TZ), "paper_test")


def ledger_state(ledger):
    return (
        ledger.cash,
        tuple((id(lot), lot.code, lot.quantity, lot.unit_cost, lot.bought_on) for lot in ledger.lots),
        ledger.realized_pnl,
        tuple(ledger.fills),
        frozenset(ledger.applied_trade_ids),
    )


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

    def test_sell_allows_legal_odd_lot_remainder(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        ledger.apply(fill("s1", Side.SELL, 1, 11, 0, 2))
        self.assertEqual(ledger.quantity("600000.SH"), 99)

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

    def test_exact_cash_buy_succeeds_and_leaves_zero_cash(self):
        ledger = PaperLedger(1000.0)
        ledger.apply(fill("exact", Side.BUY, 100, 10.0, 0.0, 1))
        self.assertEqual(ledger.cash, 0.0)
        self.assertEqual(ledger.quantity("600000.SH"), 100)

    def test_any_buy_shortfall_is_rejected_without_mutation(self):
        for fees in (1e-12, 1e-9):
            with self.subTest(fees=fees):
                ledger = PaperLedger(1000.0)
                before = ledger_state(ledger)
                with self.assertRaisesRegex(ValueError, "现金不足"):
                    ledger.apply(fill("short", Side.BUY, 100, 10.0, fees, 1))
                self.assertEqual(ledger_state(ledger), before)

    def test_buy_interrupted_during_new_lot_preparation_preserves_state(self):
        ledger = PaperLedger(1000)
        before = ledger_state(ledger)
        with patch("qiyun.ledger.Lot.__post_init__", side_effect=RuntimeError("injected")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                ledger.apply(fill("interrupted-buy", Side.BUY, 100, 1, 0, 1))
        self.assertEqual(ledger_state(ledger), before)

    def test_tiny_exact_amount_buy_keeps_cash_non_negative(self):
        ledger = PaperLedger(1e-300)
        ledger.apply(fill("tiny", Side.BUY, 100, 1e-302, 0.0, 1))
        self.assertGreaterEqual(ledger.cash, 0.0)
        self.assertTrue(isfinite(ledger.cash))

    def test_huge_fill_is_rejected_without_overflow_or_mutation(self):
        ledger = PaperLedger(1000)
        before = ledger_state(ledger)
        with self.assertRaises(ValueError):
            fill("huge-qty", Side.BUY, 10**400, 1.0, 0.0, 1)
        with self.assertRaises(ValueError):
            ledger.apply(fill("huge-price", Side.BUY, 100, 1e308, 0.0, 1))
        self.assertEqual(ledger_state(ledger), before)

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

    def test_fill_fees_must_be_finite_and_non_negative(self):
        for fees in (float("nan"), float("inf"), float("-inf"), -0.01):
            with self.subTest(fees=fees), self.assertRaises(ValueError):
                fill("bad-fees", Side.BUY, 100, 10, fees, 1)

    def test_sell_fees_exceeding_gross_are_rejected_without_mutation(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        before = ledger_state(ledger)
        with self.assertRaisesRegex(ValueError, "费用不得超过成交金额"):
            ledger.apply(fill("s1", Side.SELL, 100, 10, 1001, 2))
        self.assertEqual(ledger_state(ledger), before)

    def test_sell_fees_equal_to_gross_preserve_non_negative_cash(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        ledger.apply(fill("s1", Side.SELL, 100, 10, 1000, 2))
        self.assertGreaterEqual(ledger.cash, 0.0)
        self.assertEqual(ledger.cash, 98995.0)

    def test_buy_duplicate_trade_id_does_not_book_twice(self):
        ledger = PaperLedger(100000)
        buy = fill("b1", Side.BUY, 100, 10, 5, 1)
        ledger.apply(buy)
        before = ledger_state(ledger)
        with self.assertRaisesRegex(ValueError, "重复"):
            ledger.apply(buy)
        self.assertEqual(ledger_state(ledger), before)

    def test_sell_duplicate_trade_id_does_not_book_twice(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        sell = fill("s1", Side.SELL, 100, 11, 5, 2)
        ledger.apply(sell)
        before = ledger_state(ledger)
        with self.assertRaisesRegex(ValueError, "重复"):
            ledger.apply(sell)
        self.assertEqual(ledger_state(ledger), before)

    def test_sell_interrupted_during_remainder_preparation_preserves_state(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 200, 10, 5, 1))
        before = ledger_state(ledger)
        with patch("qiyun.ledger.Lot.__post_init__", side_effect=RuntimeError("injected")):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                ledger.apply(fill("s1", Side.SELL, 100, 11, 5, 2))
        self.assertEqual(ledger_state(ledger), before)

    def test_t_plus_one_failure_preserves_all_ledger_state(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        before = ledger_state(ledger)
        with self.assertRaisesRegex(ValueError, r"T\+1"):
            ledger.apply(fill("s1", Side.SELL, 100, 11, 5, 1))
        self.assertEqual(ledger_state(ledger), before)

    def test_insufficient_sell_quantity_preserves_all_ledger_state(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        before = ledger_state(ledger)
        with self.assertRaisesRegex(ValueError, "可卖数量不足"):
            ledger.apply(fill("s1", Side.SELL, 200, 11, 5, 2))
        self.assertEqual(ledger_state(ledger), before)

    def test_invalid_marks_are_rejected_safely(self):
        ledger = PaperLedger(100000)
        ledger.apply(fill("b1", Side.BUY, 100, 10, 5, 1))
        for mark in (None, "11", True, float("nan"), float("inf"), float("-inf"), 10**400):
            with self.subTest(mark=repr(mark)), self.assertRaises(ValueError):
                ledger.snapshot({"600000.SH": mark})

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

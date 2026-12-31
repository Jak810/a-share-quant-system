import unittest
from datetime import date

from qiyun.market_rules import (
    cancel_allowed, classify_ashare_session, resolve_instrument_rule,
    validate_order_quantity,
)


class Phase1MarketRuleRegressionTests(unittest.TestCase):
    def test_main_board_st_limit_changes_on_2026_07_06(self):
        before = resolve_instrument_rule(
            code="600000.SH", board="MAIN", is_etf=False, is_st=True,
            as_of=date(2026, 7, 3), source="sse-2026",
        )
        after = resolve_instrument_rule(
            code="600000.SH", board="MAIN", is_etf=False, is_st=True,
            as_of=date(2026, 7, 6), source="sse-2026",
        )
        self.assertEqual(before.limit_pct, 0.05)
        self.assertEqual(after.limit_pct, 0.10)

    def test_star_and_bse_buys_allow_one_share_increments(self):
        star = resolve_instrument_rule(
            code="688001.SH", board="STAR", is_etf=False, is_st=False,
            as_of=date(2026, 7, 6), source="sse-2026",
        )
        bse = resolve_instrument_rule(
            code="920001.BJ", board="BSE", is_etf=False, is_st=False,
            as_of=date(2026, 7, 6), source="bse-2026",
        )
        validate_order_quantity(201, star, side="buy")
        validate_order_quantity(101, bse, side="buy")
        validate_order_quantity(1, star, side="sell")
        with self.assertRaises(ValueError):
            validate_order_quantity(199, star, side="buy")
        with self.assertRaises(ValueError):
            validate_order_quantity(99, bse, side="buy")
        with self.assertRaises(ValueError):
            validate_order_quantity(150, resolve_instrument_rule(
                code="600000.SH", board="MAIN", is_etf=False, is_st=False,
                as_of=date(2026, 7, 6), source="sse-2026",
            ), side="buy")

    def test_post_close_and_sse_fund_closing_auction_are_date_aware(self):
        self.assertEqual(
            classify_ashare_session(15, 10, exchange="SSE", as_of=date(2026, 7, 6)),
            "post_close_fixed_price",
        )
        self.assertEqual(
            classify_ashare_session(15, 10, exchange="BSE", as_of=date(2026, 7, 6)),
            "post_close_unverified",
        )
        self.assertEqual(
            classify_ashare_session(14, 58, exchange="SSE", is_etf=True, as_of=date(2026, 7, 3)),
            "afternoon_continuous",
        )
        self.assertEqual(
            classify_ashare_session(14, 58, exchange="SSE", is_etf=True, as_of=date(2026, 7, 6)),
            "closing_auction",
        )
        self.assertFalse(cancel_allowed(9, 20))
        self.assertFalse(cancel_allowed(14, 57))
        self.assertTrue(cancel_allowed(9, 19))
        self.assertEqual(classify_ashare_session(9, 20), "opening_auction")

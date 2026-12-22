import unittest
from datetime import datetime, timedelta, timezone

from qiyun.models import AuthorizationStage
from qiyun.pretrade_gate import CheckStatus, EvidenceCheck, REQUIRED_CHECKS, build_pretrade_review


class PreTradeGateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
        self.intent = {"code": "600000.SH", "side": "buy", "shares": 100,
                       "limit_price": 10.5, "reason": "研究候选"}
        self.checks = {name: EvidenceCheck(CheckStatus.PASS, "a" * 64, self.now)
                       for name in REQUIRED_CHECKS}

    def review(self, **kwargs):
        args = dict(order_intent=self.intent, checks=self.checks,
                    stage=AuthorizationStage.PAPER, now=self.now)
        args.update(kwargs)
        return build_pretrade_review(**args)

    def test_all_pass_yields_review_not_order(self):
        r = self.review()
        self.assertEqual(r.status, "READY_FOR_HUMAN_REVIEW")
        self.assertFalse(r.order_created)
        self.assertFalse(r.broker_authorized)

    def test_missing_evidence_blocks(self):
        c = dict(self.checks); c.pop("market_data")
        self.assertEqual(self.review(checks=c).status, "BLOCKED")

    def test_fail_status_blocks(self):
        c = dict(self.checks); c["portfolio_risk"] = EvidenceCheck(CheckStatus.FAIL, "a"*64, self.now)
        self.assertTrue(any("portfolio_risk" in x for x in self.review(checks=c).blockers))

    def test_unknown_status_blocks(self):
        c = dict(self.checks); c["market_regime"] = EvidenceCheck(CheckStatus.UNKNOWN, "a"*64, self.now)
        self.assertEqual(self.review(checks=c).status, "BLOCKED")

    def test_stale_evidence_blocks(self):
        c = dict(self.checks); c["market_data"] = EvidenceCheck(CheckStatus.PASS, "a"*64, self.now-timedelta(hours=1))
        self.assertEqual(self.review(checks=c).status, "BLOCKED")

    def test_future_evidence_blocks(self):
        c = dict(self.checks); c["market_data"] = EvidenceCheck(CheckStatus.PASS, "a"*64, self.now+timedelta(minutes=1))
        self.assertEqual(self.review(checks=c).status, "BLOCKED")

    def test_bad_hash_blocks(self):
        c = dict(self.checks); c["data_quality"] = EvidenceCheck(CheckStatus.PASS, "bad", self.now)
        self.assertEqual(self.review(checks=c).status, "BLOCKED")

    def test_manual_live_never_authorizes_broker(self):
        r = self.review(stage=AuthorizationStage.MANUAL_LIVE)
        self.assertEqual(r.status, "READY_FOR_HUMAN_REVIEW")
        self.assertFalse(r.broker_authorized)
        self.assertFalse(r.order_created)

    def test_guarded_auto_blocked(self):
        self.assertEqual(self.review(stage=AuthorizationStage.GUARDED_AUTO).status, "BLOCKED")

    def test_analysis_stage_blocked(self):
        self.assertEqual(self.review(stage=AuthorizationStage.ANALYSIS).status, "BLOCKED")

    def test_invalid_lot_blocks(self):
        intent = dict(self.intent, shares=150)
        self.assertEqual(self.review(order_intent=intent).status, "BLOCKED")

    def test_non_finite_prices_block(self):
        for price in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(price=price):
                result = self.review(order_intent=dict(self.intent, limit_price=price))
                self.assertEqual(result.status, "BLOCKED")
                self.assertFalse(result.order_created)

    def test_invalid_share_types_and_ranges_block(self):
        for shares in (100.5, True, 0, -100, 100_000_001, "100"):
            with self.subTest(shares=repr(shares)):
                result = self.review(order_intent=dict(self.intent, shares=shares))
                self.assertEqual(result.status, "BLOCKED")
                self.assertFalse(result.order_created)

    def test_invalid_intent_and_evidence_types_block(self):
        self.assertEqual(self.review(order_intent=None).status, "BLOCKED")
        checks = dict(self.checks)
        checks["market_data"] = object()
        self.assertEqual(self.review(checks=checks).status, "BLOCKED")

    def test_missing_intent_blocks(self):
        intent = dict(self.intent); intent.pop("reason")
        self.assertEqual(self.review(order_intent=intent).status, "BLOCKED")

    def test_naive_now_rejected(self):
        with self.assertRaises(ValueError):
            self.review(now=datetime(2026, 12, 20, 9, 30))

    def test_review_id_deterministic(self):
        self.assertEqual(self.review().review_id, self.review().review_id)


if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import date, datetime, timedelta, timezone

from qiyun.allocation import AllocationPlan
from qiyun.data_ingest import DataBatch, OHLCVBar
from qiyun.integration import EntryReference, run_integrated_review
from qiyun.models import Account, AuthorizationStage
from qiyun.opportunity_scan import OpportunityScanConfig, scan_opportunities
from qiyun.risk_regime import RegimeAssessment
from qiyun.risk_policy import load_runtime_policy
from qiyun.universe import ScanConfig, SecurityMasterRecord
from qiyun.walk_forward import FoldResult, ReturnMetrics, ValidationWindow


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
        day = date(2026, 2, 2)
        tz = timezone(timedelta(hours=8))
        masters = [SecurityMasterRecord(f"00000{i}.SZ", f"样本{i}", "SZSE", "MAIN", "软件", date(2020, 1, 1)) for i in range(1, 4)]
        bars = []
        for master in masters:
            for i in range(25):
                p = 10 * (1 + i * .002)
                bars.append(OHLCVBar(master.code,
                    datetime.combine(day - timedelta(days=24-i), datetime.min.time(), tz) + timedelta(hours=15),
                    p, p*1.01, p*.99, p, 1_000_000, 50_000_000,
                    "vendor", "raw", False, False, False))
        batch = DataBatch(tuple(bars), "vendor", "a"*64, len(bars), "raw")
        snapshot = [{"code": m.code, "date": day.isoformat(), "change_pct": 1.0,
                     "amount": 50_000_000, "suspended": False,
                     "limit_up": False, "limit_down": False} for m in masters]
        self.opportunities = scan_opportunities(
            batch, masters, snapshot,
            OpportunityScanConfig(ScanConfig(min_average_amount=1), 1.0, 3, 10))
        self.regime = RegimeAssessment("risk_on", .75, .8, 0.0, .02,
                                       ("test fixture",), True)
        metrics = ReturnMetrics(20, .05, .03, 1.2, .6)
        window = ValidationWindow(0, 40, 40, 60, 60, 80)
        fold = FoldResult(window, metrics, metrics, metrics, (), 0.0,
                          "research_pass_pending_independent_review")
        self.folds = (fold,)
        self.account = Account(1_000_000, 1_000_000)
        self.refs = {x.code: EntryReference(x.close, x.close*.9)
                     for x in self.opportunities.opportunities}
        policy_path = __import__("pathlib").Path(__file__).resolve().parents[2] / "config" / "risk.json"
        self.policy = load_runtime_policy(policy_path, stage=AuthorizationStage.PAPER, now=self.now)
        self.kwargs = dict(
            opportunity_report=self.opportunities, regime=self.regime,
            account=self.account, entry_references=self.refs,
            sector_by_code={x.code: x.industry for x in masters},
            correlations=(), validation_folds=self.folds,
            data_quality_passed=True, strategy_research_passed=True,
            independent_validation_approved=True,
            stage=AuthorizationStage.PAPER, now=self.now, market_data_as_of=self.now,
            risk_policy=self.policy,
        )

    def run_cycle(self, **overrides):
        args = dict(self.kwargs); args.update(overrides)
        return run_integrated_review(**args)

    def test_complete_paper_cycle_reaches_human_review_with_atomic_risk_deferred(self):
        result = self.run_cycle()
        self.assertEqual(result.status, "READY_FOR_HUMAN_REVIEW")
        self.assertTrue(result.allocation.lines)
        self.assertFalse(result.blockers)
        checks = dict(result.review.checks)
        self.assertEqual(checks["central_risk_budget"], "DEFERRED")
        self.assertEqual(checks["exposure_ledgers"], "DEFERRED")
        self.assertTrue(any("延后至人工审批后的订单准入事务内" in x for x in result.warnings))
        self.assertFalse(result.order_created)
        self.assertFalse(result.broker_authorized)

    def test_malformed_central_risk_result_fails_closed_without_crashing(self):
        class RejectingService:
            def verify_result(self, result, *, account_id, policy):
                return False
        result = self.run_cycle(central_risk_service=RejectingService(),
                                central_risk_result=object(), account_id="acct")
        self.assertEqual(result.status, "BLOCKED")
        self.assertFalse(result.order_created)
        self.assertFalse(result.broker_authorized)
        self.assertTrue(any("中央风险" in item for item in result.blockers))

    def test_missing_central_policy_blocks_paper_review(self):
        result = self.run_cycle(risk_policy=None)
        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("中央风险政策快照" in x for x in result.blockers))

    def test_policy_identity_is_auditable(self):
        result = self.run_cycle()
        self.assertEqual(result.risk_policy_id, self.policy.policy_id)
        self.assertEqual(result.risk_policy_version, self.policy.version)
        self.assertEqual(result.risk_policy_sha256, self.policy.content_sha256)

    def test_malformed_source_batch_hash_blocks(self):
        from dataclasses import replace
        report = replace(self.opportunities, batch_sha256="not-a-sha256")
        result = self.run_cycle(opportunity_report=report)
        self.assertEqual(result.status, "BLOCKED")

    def test_stale_market_data_blocks(self):
        result = self.run_cycle(market_data_as_of=self.now - timedelta(hours=1))
        self.assertEqual(result.status, "BLOCKED")
        self.assertEqual(result.review.status, "BLOCKED")

    def test_bad_data_quality_blocks(self):
        result = self.run_cycle(data_quality_passed=False)
        self.assertEqual(result.status, "BLOCKED")
        self.assertTrue(any("数据质量" in x for x in result.blockers))

    def test_missing_independent_approval_blocks(self):
        result = self.run_cycle(independent_validation_approved=False)
        self.assertEqual(result.status, "BLOCKED")

    def test_zero_regime_budget_blocks(self):
        regime = RegimeAssessment("risk_off", 0, .1, .02, .06, ("risk",), True)
        result = self.run_cycle(regime=regime)
        self.assertEqual(result.status, "BLOCKED")

    def test_guarded_auto_never_passes(self):
        result = self.run_cycle(stage=AuthorizationStage.GUARDED_AUTO)
        self.assertEqual(result.status, "BLOCKED")
        self.assertFalse(result.broker_authorized)

    def test_no_entry_references_blocks(self):
        result = self.run_cycle(entry_references={})
        self.assertEqual(result.status, "BLOCKED")

    def test_no_validation_folds_blocks(self):
        result = self.run_cycle(validation_folds=())
        self.assertEqual(result.status, "BLOCKED")

    def test_incomplete_market_coverage_blocks(self):
        from dataclasses import replace
        report = replace(self.opportunities, coverage_passed=False,
                         decision_status="BLOCKED_INCOMPLETE_COVERAGE")
        result = self.run_cycle(opportunity_report=report)
        self.assertEqual(result.status, "BLOCKED")

    def test_invalid_account_blocks(self):
        result = self.run_cycle(account=Account(None, None))
        self.assertEqual(result.status, "BLOCKED")

    def test_independent_validation_label_alone_is_not_approval(self):
        result = self.run_cycle(independent_validation_approved=False)
        self.assertTrue(any("独立样本外验证" in x for x in result.blockers))

    def test_manual_live_requires_fully_approved_policy_and_trusted_central_risk(self):
        result = self.run_cycle(stage=AuthorizationStage.MANUAL_LIVE)
        self.assertEqual(result.status, "BLOCKED")
        self.assertFalse(result.order_created)
        self.assertFalse(result.broker_authorized)
        self.assertTrue(any("完整批准" in item for item in result.blockers))
        self.assertTrue(any("中央风险服务" in item for item in result.blockers))

    def test_integrated_review_is_advisory_only_and_never_creates_orders(self):
        result = self.run_cycle()
        self.assertIsNotNone(result.review)
        self.assertIn(result.status, {"BLOCKED", "READY_FOR_HUMAN_REVIEW"})
        self.assertIs(result.order_created, False)
        self.assertIs(result.broker_authorized, False)
        self.assertFalse(hasattr(result, "authorization_token"))
        self.assertFalse(hasattr(result, "broker_order_id"))


if __name__ == "__main__":
    unittest.main()

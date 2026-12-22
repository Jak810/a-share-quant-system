import unittest
from datetime import datetime, timezone, timedelta
from qiyun.models import Account, AuthorizationStage, Market, Position, Quote
from qiyun.decision import DecisionPipeline, MarketState, classify_market
from qiyun.risk_policy import load_runtime_policy
from pathlib import Path
from datetime import date
from decimal import Decimal
import tempfile
from qiyun.central_risk_service import CentralRiskService
from qiyun.risk_budget import RiskBudgetLedger
from qiyun.risk_exposure import Component, Holding


def rising_bars(n=70, start=10.0, step=0.02):
    out=[]
    for i in range(n):
        c=start+i*step
        out.append({"open":c-0.02,"high":c+0.05,"low":c-0.05,"close":c,"volume":100000})
    return out

class DecisionPipelineTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc)
        self.quote=Quote("600000", 11.4, self.now-timedelta(seconds=5), "test-feed", False, Market.SSE)
        self.account=Account(100000, 80000, (), 0, 100000)
        policy_path = Path(__file__).resolve().parents[2] / "config" / "risk.json"
        self.policy = load_runtime_policy(policy_path, stage=AuthorizationStage.PAPER, now=self.now)
        self.pipeline=DecisionPipeline(risk_policy=self.policy)

    def test_market_regime_risk_on(self):
        state=classify_market(rising_bars())
        self.assertEqual(state.label, "risk_on")
        self.assertEqual(state.risk_multiplier, 1.0)

    def test_non_finite_benchmark_close_is_rejected(self):
        bars=rising_bars()
        bars[-1]["close"]=float("nan")
        with self.assertRaisesRegex(ValueError, "有限正数"):
            classify_market(bars)
    def test_string_market_values_are_rejected(self):
        bars=rising_bars()
        bars[-1]["close"]="11.4"
        with self.assertRaises(ValueError):
            classify_market(bars)
        with self.assertRaises(ValueError):
            MarketState("neutral", "10", 10, 10, 0, 0, .5, ())

    def test_paper_candidate_is_admitted_only_through_signed_snapshot_service(self):
        import tempfile
        from pathlib import Path
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        from qiyun.risk_budget import RiskBudgetLedger
        from qiyun.risk_controlled_orders import RiskControlledOrderCoordinator
        from qiyun.risk_revaluation import CentralRiskRevaluationService
        from test_risk_controlled_orders import TestSnapshotVerifier, make_snapshot

        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "decision-paper.sqlite3"
            budget = RiskBudgetLedger(database)
            for scope, key, limit in (("ACCOUNT", "*", 10000), ("ASSET", "STOCK", 9000),
                                      ("STRATEGY", "alpha", 8000)):
                budget.configure_limit("acct", scope, key, limit)
            coordinator = RiskControlledOrderCoordinator(
                database, risk_service=CentralRiskRevaluationService(self.policy),
                snapshot_verifier=TestSnapshotVerifier(), max_snapshot_age_seconds=30,
                clock=lambda: 1_800_000_000)
            admission = PaperOrderAdmissionService(
                coordinator, token_secret=b"decision-pipeline-paper-secret-32bytes",
                clock=lambda: 1_800_000_000)
            pipeline = DecisionPipeline(risk_policy=self.policy, paper_admission_service=admission)
            quote = Quote("600000.SH", 11.4, self.now-timedelta(seconds=5), "test-feed", False, Market.SSE)
            candidate = pipeline.evaluate("600000.SH", rising_bars(), rising_bars(), quote,
                self.account, AuthorizationStage.PAPER, self.now)
            self.assertEqual(candidate.status, "PAPER_CANDIDATE")
            self.assertTrue(candidate.risk_allowed)
            self.assertFalse(candidate.order_created)
            authorization = pipeline.admit_paper_order(
                candidate, account_id="acct", asset_type="STOCK", strategy_id="alpha",
                reservation_idempotency_key="decision-reserve", client_order_id="decision-client",
                snapshot=make_snapshot(nonce="decision-snapshot"))
            self.assertEqual(authorization.environment, "PAPER")
            self.assertEqual(authorization.instrument, "600000.SH")
            self.assertEqual(coordinator.orders.get_order(authorization.order_id).status, "CREATED")

    def test_paper_admission_bridge_rejects_unreviewed_or_missing_snapshot(self):
        with self.assertRaises(PermissionError):
            self.pipeline.admit_paper_order(object(), account_id="acct", asset_type="STOCK",
                strategy_id="alpha", reservation_idempotency_key="r", client_order_id="c", snapshot=None)

    def test_analysis_stage_never_returns_shares(self):
        result=self.pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                                      self.account, AuthorizationStage.ANALYSIS, self.now)
        self.assertEqual(result.status, "ANALYSIS_ONLY")
        self.assertEqual(result.shares, 0)
        self.assertFalse(result.order_created)

    def test_paper_candidate_no_order(self):
        result=self.pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                                      self.account, AuthorizationStage.PAPER, self.now)
        self.assertFalse(result.risk_allowed)
        self.assertIn("中央风险服务", result.reason)
        self.assertEqual(result.shares, 0)
        self.assertFalse(result.order_created)

    def test_delayed_quote_rejected(self):
        q=Quote("600000",11.4,self.now,"test-feed",True,Market.SSE)
        result=self.pipeline.evaluate("600000",rising_bars(),rising_bars(),q,self.account,
                                      AuthorizationStage.PAPER,self.now)
        self.assertEqual(result.status,"REJECTED")
        self.assertEqual(result.shares,0)

    def test_naive_timestamp_rejected(self):
        q=Quote("600000",11.4,datetime.now(),"test-feed",False,Market.SSE)
        result=self.pipeline.evaluate("600000",rising_bars(),rising_bars(),q,self.account,
                                      AuthorizationStage.PAPER,self.now)
        self.assertIn("时区",result.reason)

    def test_risk_off_market_blocks_new_buy(self):
        falling=[]
        for i in range(70):
            c=20.0-i*0.05
            falling.append({"open":c+0.02,"high":c+0.05,"low":c-0.05,"close":c,"volume":100000})
        result=self.pipeline.evaluate("600000",rising_bars(),falling,self.quote,self.account,
                                      AuthorizationStage.PAPER,self.now)
        self.assertFalse(result.risk_allowed)
        self.assertIn("风险规避",result.reason)

    def test_manual_live_requires_approved_policy(self):
        result = self.pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                                        self.account, AuthorizationStage.MANUAL_LIVE, self.now)
        self.assertFalse(result.risk_allowed)
        self.assertIn("已批准", result.reason)

    def test_policy_identity_is_attached_to_decision(self):
        result = self.pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                                        self.account, AuthorizationStage.PAPER, self.now)
        self.assertEqual(result.risk_policy_id, self.policy.policy_id)
        self.assertEqual(result.risk_policy_version, self.policy.version)
        self.assertEqual(result.risk_policy_sha256, self.policy.content_sha256)

    def test_guarded_auto_stage_rejected(self):
        result=self.pipeline.evaluate("600000",rising_bars(),rising_bars(),self.quote,self.account,
                                      AuthorizationStage.GUARDED_AUTO,self.now)
        self.assertFalse(result.risk_allowed)
        self.assertIn("未实现自动执行",result.reason)

    def test_existing_holding_rejected(self):
        account=Account(100000,80000,(Position("600000",100,10,11,100),),0,100000)
        result=self.pipeline.evaluate("600000",rising_bars(),rising_bars(),self.quote,account,
                                      AuthorizationStage.PAPER,self.now)
        self.assertFalse(result.risk_allowed)
        self.assertEqual(result.shares,0)

    def test_legacy_central_reservation_cannot_authorize_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = RiskBudgetLedger(Path(tmp) / "budget.sqlite3")
            for scope, key, limit in (("ACCOUNT", "*", 1000), ("ASSET", "STOCK", 800),
                                      ("ASSET", "ETF", 500), ("STRATEGY", "alpha", 500)):
                ledger.configure_limit("acct", scope, key, limit)
            service = CentralRiskService(ledger)
            with self.assertRaises(PermissionError):
                service.assess_and_reserve(
                    account_id="acct", asset_type="STOCK", strategy_id="alpha",
                    risk_amount=10, idempotency_key="decision-intent-1", policy=self.policy,
                    holdings=[Holding("600001.SH", "STOCK", 100)], etf_components={},
                    security_metadata={"600001.SH": Component("600001.SH", Decimal("1"), "银行", ("高股息",))},
                    as_of=date(2026, 12, 21), stage=AuthorizationStage.PAPER)
            pipeline = DecisionPipeline(risk_policy=self.policy, central_risk_service=service)
            result = pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                self.account, AuthorizationStage.PAPER, self.now, account_id="acct")
            self.assertFalse(result.risk_allowed)
            self.assertFalse(result.order_created)

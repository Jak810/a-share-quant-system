import unittest
from datetime import datetime, timezone, timedelta
from qiyun.models import Account, AuthorizationStage, Market, Position, Quote
from qiyun.decision import DecisionPipeline, MarketState, classify_market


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
        self.pipeline=DecisionPipeline()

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

    def test_analysis_stage_never_returns_shares(self):
        result=self.pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                                      self.account, AuthorizationStage.ANALYSIS, self.now)
        self.assertEqual(result.status, "ANALYSIS_ONLY")
        self.assertEqual(result.shares, 0)
        self.assertFalse(result.order_created)

    def test_paper_candidate_no_order(self):
        result=self.pipeline.evaluate("600000", rising_bars(), rising_bars(), self.quote,
                                      self.account, AuthorizationStage.PAPER, self.now)
        self.assertTrue(result.risk_allowed, result.reason)
        self.assertGreaterEqual(result.shares, 100)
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

if __name__ == '__main__': unittest.main()

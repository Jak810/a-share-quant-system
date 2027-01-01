import unittest
from datetime import datetime, timedelta, timezone

import numpy as np

from qiyun.algorithm_library import (
    DEPENDENCY_CHOICE, EIGHT_FAMILIES, CapitalFlowSnapshot, FundamentalSnapshot,
    OrderBookLevel, OrderBookSnapshot, VolumeBar, capital_flow_scores,
    composite_multi_factor_scores, cross_sectional_momentum, evaluate_submethod,
    ewma_volatility, factor_neutral_weights, growth_scores, liquidity_scores,
    mean_variance_weights, ml_forecast, multi_timeframe_signal, order_book_imbalance,
    quality_scores, risk_budget_weights, risk_parity_weights, select_strategy_for_regime,
    tabular_q_policy, value_scores, volatility_target_exposure, volume_distribution,
)
from qiyun.autonomous_research import generate_hypotheses, run_autonomous_research
from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.market_rules import (
    classify_ashare_session, estimate_market_impact_bps, resolve_instrument_rule,
    validate_price_limit,
)
from qiyun.orderflow import TradeTick
from qiyun.performance_analytics import evaluate_extended_performance, rank_strategies
from qiyun.strategy_evolution import StrategyEvolutionRegistry
from qiyun.strategy_families import generate_family_orders
from datetime import date
import tempfile
from pathlib import Path


UTC = timezone.utc
START = datetime(2025, 1, 2, 15, tzinfo=UTC)


def closes_bars(series):
    bars = []
    length = len(next(iter(series.values())))
    for index in range(length):
        stamp = START + timedelta(days=index)
        for code, closes in series.items():
            price = float(closes[index])
            bars.append(HistoricalBar(code, stamp, price, price, "fixture"))
    return bars


class EightFamilyLibraryTests(unittest.TestCase):
    def test_eight_families_are_catalogued_and_heavy_ml_packages_are_not_required(self):
        self.assertEqual(len(EIGHT_FAMILIES), 8)
        self.assertIn("numpy", DEPENDENCY_CHOICE["xgboost"])
        self.assertIn("not installed", DEPENDENCY_CHOICE["torch"])

    def test_value_quality_growth_require_fundamental_contract(self):
        with self.assertRaisesRegex(ValueError, "基本面"):
            value_scores(None)
        fundamentals = {
            "600000": FundamentalSnapshot("600000", earnings_yield=0.08, roe=0.12, leverage=0.4, earnings_growth=0.10),
            "000001": FundamentalSnapshot("000001", earnings_yield=0.03, roe=0.06, leverage=0.7, earnings_growth=0.02),
            "000002": FundamentalSnapshot("000002", earnings_yield=0.05, roe=0.09, leverage=0.5, earnings_growth=0.04),
        }
        self.assertEqual(max(value_scores(fundamentals), key=value_scores(fundamentals).get), "600000")
        self.assertEqual(max(quality_scores(fundamentals), key=quality_scores(fundamentals).get), "600000")
        self.assertEqual(max(growth_scores(fundamentals), key=growth_scores(fundamentals).get), "600000")

    def test_liquidity_and_capital_flow_require_their_contracts(self):
        with self.assertRaisesRegex(ValueError, "流动性"):
            liquidity_scores(None)
        with self.assertRaisesRegex(ValueError, "资金流"):
            capital_flow_scores(None)
        volumes = {
            "600000": VolumeBar("600000", 10, 1000, 20000),
            "000001": VolumeBar("000001", 10, 1000, 8000),
        }
        self.assertGreater(liquidity_scores(volumes)["600000"], liquidity_scores(volumes)["000001"])
        flows = {
            "600000": CapitalFlowSnapshot("600000", 500, 1000),
            "000001": CapitalFlowSnapshot("000001", -200, 1000),
        }
        self.assertGreater(capital_flow_scores(flows)["600000"], capital_flow_scores(flows)["000001"])

    def test_price_multi_factor_still_runs_without_fundamentals(self):
        bars = closes_bars({
            "600000": [10 + i * 0.05 for i in range(30)],
            "000001": [10 + ((-1) ** i) * 0.4 for i in range(30)],
        })
        scores = composite_multi_factor_scores(bars)
        self.assertEqual(set(scores), {"600000", "000001"})
        with self.assertRaisesRegex(ValueError, "基本面"):
            composite_multi_factor_scores(bars, weights={"value": 1.0})

    def test_machine_learning_methods_forecast_from_lagged_returns_only(self):
        closes = [10.0]
        for index in range(1, 48):
            closes.append(closes[-1] * (1.01 if index % 3 else 0.994))
        for method in ("time_series_forecast", "xgboost", "random_forest", "neural_network"):
            forecast = ml_forecast(method, closes)
            mutated = list(closes)
            again = ml_forecast(method, mutated)
            self.assertEqual(forecast, again)
            self.assertTrue(np.isfinite(forecast))
        bars = closes_bars({"600000": closes})
        orders = generate_family_orders("machine_learning", bars, {"method": "random_forest"})
        self.assertTrue(orders)

    def test_trend_momentum_cross_section_and_multi_timeframe_disagree_with_noise(self):
        up = [10 * (1.01 ** i) for i in range(30)]
        down = [12 * (0.99 ** i) for i in range(30)]
        scores = cross_sectional_momentum({"600000": up, "000001": down}, lookback=10)
        self.assertGreater(scores["600000"], scores["000001"])
        self.assertEqual(multi_timeframe_signal(up, fast=5, slow=20), 1)
        self.assertEqual(multi_timeframe_signal(down, fast=5, slow=20), -1)
        mixed = up[:25] + [up[24] * (0.995 ** i) for i in range(1, 6)]
        self.assertGreater(mixed[-1] / mixed[-21] - 1.0, 0.0)
        self.assertLess(mixed[-1] / mixed[-6] - 1.0, 0.0)
        self.assertEqual(multi_timeframe_signal(mixed, fast=5, slow=20), 0)

    def test_volatility_forecast_and_targeting_cut_exposure_when_vol_rises(self):
        calm = [10 * (1.001 ** i) for i in range(40)]
        wild = [10.0]
        for index in range(1, 40):
            wild.append(wild[-1] * (1.04 if index % 2 == 0 else 0.96))
        self.assertGreater(ewma_volatility(wild), ewma_volatility(calm))
        self.assertGreater(volatility_target_exposure(calm), volatility_target_exposure(wild))
        with self.assertRaisesRegex(ValueError, "卖波|隐含波动率"):
            evaluate_submethod("volatility", "risk_premium", implied_vol=0.2, realized_vol=0.1)

    def test_portfolio_methods_satisfy_distinct_objectives(self):
        rng = np.random.default_rng(4)
        low = rng.normal(0.001, 0.005, 50)
        high = rng.normal(0.002, 0.03, 50)
        returns = np.column_stack([low, high])
        expected = np.array([0.001, 0.002])
        mv = mean_variance_weights(returns, expected, max_weight=0.8)
        rp = risk_parity_weights(returns)
        rb = risk_budget_weights(returns, (0.7, 0.3))
        self.assertAlmostEqual(float(mv.sum()), 1.0, places=6)
        self.assertGreater(rp[0], rp[1])
        self.assertGreater(rb[0], rb[1])
        self.assertFalse(np.allclose(mv, rp))
        neutral = factor_neutral_weights((0.7, 0.3), np.array([[1.0], [1.0]]))
        self.assertAlmostEqual(float(neutral @ np.array([1.0, 1.0])), 0.0, places=6)

    def test_microstructure_fails_closed_without_contracts_and_works_on_fixtures(self):
        with self.assertRaisesRegex(ValueError, "Level-2"):
            order_book_imbalance(None)
        book = OrderBookSnapshot(
            "600000",
            (OrderBookLevel(10.0, 800),),
            (OrderBookLevel(10.1, 200),),
            "fixture-l2",
        )
        self.assertGreater(order_book_imbalance(book), 0)
        ticks = (
            TradeTick(START, 10.0, 1000, "BUY", "tape"),
            TradeTick(START + timedelta(seconds=1), 10.0, 200, "SELL", "tape"),
        )
        self.assertGreater(evaluate_submethod("market_microstructure", "order_flow", ticks=ticks), 0)
        dist = volume_distribution([10, 12, 11, 40, 38, 9])
        self.assertAlmostEqual(sum(dist), 1.0)
        with self.assertRaisesRegex(ValueError, "微观结构"):
            generate_family_orders("market_microstructure", closes_bars({"600000": [10, 11, 12]}))

    def test_adaptive_selection_and_q_learning_are_regime_specific(self):
        chosen = select_strategy_for_regime("risk_off", {
            "volatility": 0.2, "portfolio_optimization": 0.8, "trend_momentum": 1.5,
        })
        self.assertEqual(chosen, "portfolio_optimization")
        with self.assertRaisesRegex(ValueError, "未知市场状态"):
            select_strategy_for_regime("unknown", {"volatility": 1.0})
        closes = [10 * (1.01 ** i) for i in range(40)]
        policy = tabular_q_policy(closes)
        self.assertTrue(policy)
        self.assertTrue(all(action in {0, 1, 2} for action in policy.values()))


class AutonomousResearchAndLocalizationTests(unittest.TestCase):
    def test_autonomous_research_ranks_without_live_permission(self):
        bars = closes_bars({
            "600000": [10 + i * 0.04 for i in range(36)],
            "000001": [11 + ((-1) ** i) * 0.2 + i * 0.01 for i in range(36)],
        })
        hypotheses = generate_hypotheses(("trend_momentum", "multi_factor"))
        self.assertTrue(hypotheses)
        result = run_autonomous_research(bars, FeeSchedule(0.0003, 5, 0.0005, 0.00001), max_experiments=4)
        self.assertFalse(result.live_permission)
        self.assertTrue(result.hypotheses)
        self.assertTrue(any("合成夹具" in note for note in result.notes))

    def test_etf_settlement_must_be_explicit_and_bse_limits_apply(self):
        with self.assertRaisesRegex(ValueError, "ETF结算周期"):
            resolve_instrument_rule(
                code="510300.SH", board="MAIN", is_etf=True, is_st=False,
                as_of=date(2026, 1, 5), source="fixture",
            )
        with self.assertRaisesRegex(ValueError, "ETF涨跌幅"):
            resolve_instrument_rule(
                code="510300.SH", board="MAIN", is_etf=True, is_st=False,
                as_of=date(2026, 1, 5), source="fixture", explicit_t_plus=0,
            )
        etf = resolve_instrument_rule(
            code="510300.SH", board="MAIN", is_etf=True, is_st=False,
            as_of=date(2026, 1, 5), source="fixture", explicit_t_plus=0,
            explicit_limit_pct=0.10,
        )
        self.assertEqual(etf.t_plus, 0)
        bse = resolve_instrument_rule(
            code="830001.BJ", board="BSE", is_etf=False, is_st=False,
            as_of=date(2026, 1, 5), source="fixture",
        )
        self.assertEqual(bse.limit_pct, 0.30)
        self.assertEqual(bse.t_plus, 1)
        self.assertEqual(classify_ashare_session(9, 20), "opening_auction")
        self.assertEqual(classify_ashare_session(14, 58), "closing_auction")
        validate_price_limit(10.5, 10.0, bse)
        with self.assertRaisesRegex(ValueError, "涨跌幅"):
            validate_price_limit(14.0, 10.0, bse)
        with self.assertRaisesRegex(ValueError, "流动性"):
            estimate_market_impact_bps(100000, 1000, participation_cap=0.1)

    def test_ranking_penalizes_turnover_and_lifecycle_cannot_grant_live(self):
        dates = [date(2026, 1, day) for day in range(1, 8)]
        smooth = evaluate_extended_performance(
            dates, [100, 101, 102, 101, 103, 104, 105], initial_equity=100,
            turnover=0.1, liquidity_score=1.0, out_of_sample=True,
        )
        churn = evaluate_extended_performance(
            dates, [100, 110, 95, 120, 90, 130, 140], initial_equity=100,
            turnover=2.0, liquidity_score=0.2, out_of_sample=True,
        )
        ranks = rank_strategies([smooth, churn])
        self.assertEqual(ranks[0], 1)
        with tempfile.TemporaryDirectory() as tmp:
            registry = StrategyEvolutionRegistry(Path(tmp) / "evo.sqlite")
            now = datetime(2026, 1, 5, tzinfo=UTC)
            registry.register("alpha", "1.0.0", {"lookback": 20}, now)
            promoted = registry.promote_or_retire("alpha", "1.0.0", promote=True, recorded_at=now)
            self.assertEqual(promoted.status, "PROMOTED_PAPER")
            self.assertFalse(promoted.live_permission)
            retired = registry.promote_or_retire("alpha", "1.0.0", promote=False, recorded_at=now)
            self.assertEqual(retired.status, "RETIRED")
            with self.assertRaises(PermissionError):
                registry.grant_live("alpha", "1.0.0")

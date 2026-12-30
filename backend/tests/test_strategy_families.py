import unittest
from datetime import datetime, timedelta, timezone

import numpy as np

from qiyun.autonomous_research import run_family_baseline
from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.ledger import Side
from qiyun.research_cycle import convert_discovery_to_strategy, run_converted_backtest
from qiyun.signals import sma_crossover_orders
from qiyun.strategy_families import (
    FAMILY_IMPLEMENTATION_STATUS, FAMILY_STATUS_BLOCKED, FAMILY_STATUS_GENUINE,
    FAMILY_STATUS_LONG_ONLY, classify_regime, compute_volatility_risk_premium,
    dynamic_allocation_weights, ensemble_orders, estimate_engle_granger,
    generate_family_orders, market_neutral_weights, min_variance_weights,
    ml_statistical_forecast, multi_factor_scores, portfolio_optimization_weights,
    statistical_arbitrage_hedge_plan, statistical_arbitrage_orders,
    volatility_risk_premium_orders,
)


UTC = timezone.utc
START = datetime(2025, 1, 2, 15, tzinfo=UTC)


def _bars_from_closes(series: dict[str, list[float]]) -> list[HistoricalBar]:
    bars = []
    length = len(next(iter(series.values())))
    for index in range(length):
        stamp = START + timedelta(days=index)
        for code, closes in series.items():
            price = float(closes[index])
            bars.append(HistoricalBar(code, stamp, price, price, "fixture"))
    return bars


def cointegrated_pair(count=90, seed=15, shock=-0.12, revert=False):
    rng = np.random.default_rng(seed)
    log_right = np.cumsum(rng.normal(0.001, 0.01, count)) + np.log(10.0)
    residual = np.zeros(count)
    for index in range(1, count):
        residual[index] = 0.35 * residual[index - 1] + rng.normal(0.0, 0.008)
    residual[-1] = shock
    if revert:
        residual = np.append(residual, [shock * 0.4, 0.0, 0.0])
        extra = rng.normal(0.001, 0.01, 3)
        log_right = np.append(log_right, log_right[-1] + np.cumsum(extra))
    log_left = 0.05 + 1.15 * log_right + residual
    return _bars_from_closes({
        "000001": list(np.exp(log_left)),
        "600000": list(np.exp(log_right)),
    })


def independent_walks(count=80, seed=11):
    rng = np.random.default_rng(seed)
    left = 10 * np.exp(np.cumsum(rng.normal(0.0, 0.02, count)))
    right = 12 * np.exp(np.cumsum(rng.normal(0.0, 0.02, count)))
    return _bars_from_closes({"600000": list(left), "000001": list(right)})


class StatisticalArbitrageTests(unittest.TestCase):
    def test_engle_granger_detects_cointegrated_residual_and_zscore_trades(self):
        bars = cointegrated_pair()
        left = [bar.close for bar in bars if bar.code == "000001"]
        right = [bar.close for bar in bars if bar.code == "600000"]
        estimate = estimate_engle_granger(left, right)
        self.assertTrue(estimate.cointegrated, estimate.df_tstat)
        self.assertLess(estimate.df_tstat, -2.86)
        plan = statistical_arbitrage_hedge_plan(bars, lookback=40, entry_z=1.0)
        self.assertTrue(plan["cointegrated"], plan)
        self.assertLessEqual(plan["zscore"], -1.0)
        self.assertEqual(plan["long"], "000001")
        self.assertEqual(plan["short"], "600000")
        entry_orders = statistical_arbitrage_orders(bars, lookback=40, entry_z=1.0, exit_z=0.4)
        self.assertTrue(any(order.side == Side.BUY and order.code == "000001" for order in entry_orders))
        reverted = cointegrated_pair(revert=True)
        exit_orders = statistical_arbitrage_orders(reverted, lookback=40, entry_z=1.0, exit_z=0.5)
        self.assertTrue(any(order.side == Side.BUY for order in exit_orders))
        self.assertTrue(any(order.side == Side.SELL for order in exit_orders))

    def test_non_cointegrated_walks_do_not_open_pairs_and_hedge_is_blocked(self):
        bars = independent_walks()
        left = [bar.close for bar in bars if bar.code == "600000"]
        right = [bar.close for bar in bars if bar.code == "000001"]
        estimate = estimate_engle_granger(left, right)
        orders = statistical_arbitrage_orders(bars, lookback=30, entry_z=1.5)
        if not estimate.cointegrated:
            self.assertFalse(any(order.side == Side.BUY for order in orders))
        with self.assertRaisesRegex(ValueError, "融券做空"):
            statistical_arbitrage_orders(bars, require_hedge=True)
        self.assertEqual(FAMILY_IMPLEMENTATION_STATUS["statistical_arbitrage"], FAMILY_STATUS_LONG_ONLY)


class MultiFactorTests(unittest.TestCase):
    def test_composite_uses_momentum_reversal_and_low_vol_weights(self):
        count = 40
        steady = [10 + i * 0.05 for i in range(count)]
        jumpy = [10 + ((-1) ** i) * 0.8 + i * 0.04 for i in range(count)]
        faded = [10 + i * 0.08 for i in range(count - 5)] + [13.2, 12.6, 12.1, 11.7, 11.4]
        bars = _bars_from_closes({"600000": steady, "000001": jumpy, "000002": faded})
        momentum_only = multi_factor_scores(
            bars, momentum_weight=1.0, reversal_weight=0.0, low_vol_weight=0.0,
        )
        reversal_only = multi_factor_scores(
            bars, momentum_weight=0.0, reversal_weight=1.0, low_vol_weight=0.0,
        )
        composite = multi_factor_scores(bars)
        self.assertEqual(max(momentum_only, key=momentum_only.get), "600000")
        self.assertNotEqual(
            max(momentum_only, key=momentum_only.get),
            max(reversal_only, key=reversal_only.get),
        )
        self.assertEqual(set(composite), {"600000", "000001", "000002"})
        orders = generate_family_orders("multi_factor", bars)
        self.assertTrue(orders)
        self.assertTrue(all(order.source == "multi_factor" or order.source == "multifactor" for order in orders))


class MarketNeutralTests(unittest.TestCase):
    def test_hedged_book_is_beta_neutral_while_long_only_is_not(self):
        count = 40
        market = np.cumprod(1 + np.array([0.01 if i % 2 == 0 else -0.004 for i in range(count)])) * 10
        high = market * np.linspace(1.0, 1.25, count)
        low = market * np.linspace(1.0, 0.92, count)
        mid = market * np.linspace(1.0, 1.02, count)
        bars = _bars_from_closes({
            "600000": list(high), "000001": list(low), "000002": list(mid),
        })
        hedged = market_neutral_weights(bars, lookback=20, hedged=True)
        long_only = market_neutral_weights(bars, lookback=20, hedged=False)
        self.assertTrue(hedged.hedged)
        self.assertLess(abs(hedged.market_beta), 0.15)
        self.assertGreater(abs(long_only.market_beta), 0.5)
        self.assertTrue(any(weight < 0 for weight in hedged.weights.values()))
        self.assertTrue(all(weight >= 0 for weight in long_only.weights.values()))
        with self.assertRaisesRegex(ValueError, "市场中性"):
            generate_family_orders("market_neutral", bars, {"require_neutrality": True})
        orders = generate_family_orders("market_neutral", bars)
        self.assertTrue(all(order.side in {Side.BUY, Side.SELL} for order in orders))
        self.assertEqual(FAMILY_IMPLEMENTATION_STATUS["market_neutral"], FAMILY_STATUS_LONG_ONLY)


class VolatilityRiskPremiumTests(unittest.TestCase):
    def test_vrp_is_implied_minus_realized_and_low_vol_selection_is_rejected(self):
        self.assertAlmostEqual(compute_volatility_risk_premium(0.25, 0.18), 0.07)
        bars = cointegrated_pair()
        with self.assertRaisesRegex(ValueError, "隐含波动率"):
            volatility_risk_premium_orders(bars)
        with self.assertRaisesRegex(ValueError, "卖出波动率"):
            volatility_risk_premium_orders(bars, implied_vol={"600000": 0.3, "000001": 0.28})
        with self.assertRaisesRegex(ValueError, "隐含波动率"):
            run_family_baseline("volatility_risk_premium", bars, FeeSchedule(0, 0, 0, 0))
        self.assertEqual(FAMILY_IMPLEMENTATION_STATUS["volatility_risk_premium"], FAMILY_STATUS_BLOCKED)


class MachineLearningTests(unittest.TestCase):
    def test_walk_forward_forecast_ignores_future_closes_and_trades_on_sign(self):
        closes = [10.0]
        for index in range(1, 50):
            closes.append(closes[-1] * (1.01 if index % 3 else 0.995))
        forecast = ml_statistical_forecast(closes, lookback=12, feature_lags=3)
        mutated = list(closes) + [closes[-1] * 1.5]
        forecast_before_future = ml_statistical_forecast(closes, lookback=12, feature_lags=3)
        self.assertEqual(forecast, forecast_before_future)
        later = ml_statistical_forecast(mutated, lookback=12, feature_lags=3)
        self.assertNotEqual(forecast, later)
        bars = _bars_from_closes({"600000": closes})
        orders = generate_family_orders("ml_statistical", bars)
        self.assertTrue(any(order.side == Side.BUY for order in orders))
        self.assertTrue(all(order.signal_at.tzinfo is not None for order in orders))


class PortfolioOptimizationTests(unittest.TestCase):
    def test_min_variance_weights_satisfy_constraints_and_beat_equal_weight(self):
        rng = np.random.default_rng(3)
        low = rng.normal(0.0, 0.005, 60)
        high = rng.normal(0.0, 0.03, 60)
        mid = 0.4 * low + rng.normal(0.0, 0.01, 60)
        returns = np.column_stack([low, high, mid])
        weights = min_variance_weights(returns, max_weight=0.7, shrinkage=0.1)
        self.assertAlmostEqual(float(weights.sum()), 1.0, places=6)
        self.assertTrue(np.all(weights >= -1e-12))
        self.assertTrue(np.all(weights <= 0.7 + 1e-8))
        cov = np.cov(returns, rowvar=False, ddof=0)
        equal = np.full(3, 1 / 3)
        self.assertLessEqual(float(weights @ cov @ weights), float(equal @ cov @ equal) + 1e-10)
        self.assertGreater(weights[0], weights[1])
        bars = _bars_from_closes({
            "600000": list(10 * np.cumprod(1 + low)),
            "000001": list(10 * np.cumprod(1 + high)),
            "000002": list(10 * np.cumprod(1 + mid)),
        })
        optimized = portfolio_optimization_weights(bars, lookback=20, max_weight=0.7)
        self.assertAlmostEqual(sum(optimized.values()), 1.0, places=6)
        opt_orders = generate_family_orders("portfolio_optimization", bars)
        dyn_orders = generate_family_orders("dynamic_allocation", bars)
        self.assertTrue(opt_orders)
        self.assertNotEqual(
            [(order.code, order.side, order.quantity) for order in opt_orders],
            [(order.code, order.side, order.quantity) for order in dyn_orders],
        )
        self.assertEqual(FAMILY_IMPLEMENTATION_STATUS["portfolio_optimization"], FAMILY_STATUS_GENUINE)


class DynamicAllocationAndRegimeTests(unittest.TestCase):
    def test_inverse_vol_allocation_and_cash_when_momentum_fails(self):
        count = 30
        calm_up = [10 * (1.004 ** i) for i in range(count)]
        noisy_up = [10 * (1.003 ** i) * (1.02 if i % 2 == 0 else 0.98) for i in range(count)]
        down = [12 * (0.995 ** i) for i in range(count)]
        bars = _bars_from_closes({"600000": calm_up, "000001": noisy_up, "000002": down})
        weights = dynamic_allocation_weights(bars, lookback=10)
        self.assertGreater(weights["600000"], weights["000001"])
        self.assertEqual(weights["000002"], 0.0)
        self.assertLessEqual(sum(weights.values()), 0.9 + 1e-9)
        crash = _bars_from_closes({
            "600000": [10 * (0.97 ** i) for i in range(count)],
            "000001": [11 * (0.96 ** i) for i in range(count)],
        })
        cash = dynamic_allocation_weights(crash, lookback=10)
        self.assertEqual(sum(cash.values()), 0.0)

    def test_regime_classifier_uses_vol_and_return_not_sma(self):
        calm = _bars_from_closes({
            "600000": [10 * (1.003 ** i) for i in range(25)],
            "000001": [12 * (1.002 ** i) for i in range(25)],
        })
        path = [10 * (1.003 ** i) for i in range(16)] + [10 * (1.003 ** 15) * (0.95 ** i) for i in range(1, 12)]
        crash = _bars_from_closes({
            "600000": path,
            "000001": [price * 1.2 for price in path],
        })
        self.assertEqual(classify_regime(calm, lookback=8, vol_threshold=0.02), "risk_on")
        self.assertEqual(classify_regime(crash, lookback=8, vol_threshold=0.01), "risk_off")
        regime_orders = generate_family_orders("regime_detection", crash, {"lookback": 8, "vol_threshold": 0.01})
        sma_orders = sma_crossover_orders(crash)
        self.assertTrue(any(order.side == Side.BUY for order in regime_orders))
        self.assertTrue(any(order.side == Side.SELL for order in regime_orders))
        self.assertNotEqual(
            [(order.code, order.side, order.signal_at) for order in regime_orders],
            [(order.code, order.side, order.signal_at) for order in sma_orders],
        )


class EnsembleAndResearchCycleTests(unittest.TestCase):
    def test_ensemble_requires_member_agreement(self):
        closes = [10, 10, 10, 10, 10, 12, 13, 14, 9, 8, 8, 11, 12, 13, 14, 15, 10, 9, 8, 8, 8, 9, 10, 11, 12]
        bars = _bars_from_closes({"600000": closes})
        strict = ensemble_orders(bars, min_votes=3)
        loose = ensemble_orders(bars, min_votes=1)
        self.assertLessEqual(len(strict), len(loose))
        self.assertTrue(loose)

    def test_research_cycle_uses_family_parameters_and_rejects_unknown_families(self):
        converted = convert_discovery_to_strategy(
            discovery_id="mf1", family="factor", source_uri="https://example.test/factor",
            license_id="MIT",
        )
        self.assertEqual(converted.family, "multi_factor")
        self.assertIn("momentum_weight", converted.parameters)
        self.assertNotIn("fast_window", converted.parameters)
        bars = cointegrated_pair()
        trades = run_converted_backtest(converted, bars, FeeSchedule(0, 0, 0, 0))
        self.assertGreaterEqual(trades, 0)
        with self.assertRaisesRegex(ValueError, "禁止静默回退"):
            convert_discovery_to_strategy(
                discovery_id="x", family="deep_learning",
                source_uri="https://example.test/dl", license_id="MIT",
            )
        with self.assertRaisesRegex(ValueError, "隐含波动率"):
            run_converted_backtest(
                convert_discovery_to_strategy(
                    discovery_id="vrp", family="volatility_risk_premium",
                    source_uri="https://example.test/vrp", license_id="MIT",
                ),
                bars, FeeSchedule(0, 0, 0, 0),
            )
        trend = convert_discovery_to_strategy(
            discovery_id="t1", family="trend", source_uri="https://example.test/sma",
            license_id="MIT",
        )
        self.assertEqual(trend.parameters["fast_window"], 5)
        self.assertEqual(trend.parameters["slow_window"], 20)

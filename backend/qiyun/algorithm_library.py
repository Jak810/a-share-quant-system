"""Eight-family global algorithm library for A-share research.

This module extends the existing strategy-family path. It does not create a
second backtester, broker, or risk engine. Sub-methods that need fundamentals,
capital flow, Level-2 books, or implied volatility declare an input contract
and fail closed when that contract is missing. Heavy ML packages are not
required: random forests, gradient boosting and neural nets are local numpy
implementations so CI stays on the pinned lockfile.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, sqrt
from typing import Mapping, Sequence

import numpy as np

from .orderflow import TradeTick, analyze_trade_flow
from .strategy_families import (
    classify_regime, compute_volatility_risk_premium, dynamic_allocation_weights,
    estimate_engle_granger, market_neutral_weights, min_variance_weights,
    ml_statistical_forecast, multi_factor_scores, realized_volatility,
)


STATUS_GENUINE = "genuine"
STATUS_APPROXIMATION = "approximation"
STATUS_BLOCKED = "blocked"
STATUS_BLOCKED_ON_DATA = "blocked_on_data"
STATUS_INCOMPLETE = "incomplete"

EIGHT_FAMILIES = (
    "multi_factor",
    "statistical_arbitrage",
    "machine_learning",
    "trend_momentum",
    "volatility",
    "portfolio_optimization",
    "market_microstructure",
    "adaptive_reinforcement",
)

DEPENDENCY_CHOICE = {
    "xgboost": "not installed; local second-order gradient boosting on numpy",
    "scikit-learn": "not installed; local random forest and ridge on numpy",
    "torch": "not installed; local one-hidden-layer MLP on numpy",
}


@dataclass(frozen=True)
class SubMethodCapability:
    family: str
    method: str
    status: str
    required_inputs: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class FundamentalSnapshot:
    code: str
    earnings_yield: float | None = None
    book_to_price: float | None = None
    roe: float | None = None
    leverage: float | None = None
    earnings_growth: float | None = None
    revenue_growth: float | None = None


@dataclass(frozen=True)
class CapitalFlowSnapshot:
    code: str
    net_inflow: float
    turnover: float


@dataclass(frozen=True)
class VolumeBar:
    code: str
    close: float
    volume: float
    amount: float


@dataclass(frozen=True)
class OrderBookLevel:
    price: float
    size: float


@dataclass(frozen=True)
class OrderBookSnapshot:
    code: str
    bids: tuple[OrderBookLevel, ...]
    asks: tuple[OrderBookLevel, ...]
    source: str


SUBMETHOD_CAPABILITIES: tuple[SubMethodCapability, ...] = (
    SubMethodCapability("multi_factor", "momentum", STATUS_GENUINE, ("closes",), "Price momentum."),
    SubMethodCapability("multi_factor", "reversal", STATUS_GENUINE, ("closes",), "Short-term reversal."),
    SubMethodCapability("multi_factor", "value", STATUS_BLOCKED_ON_DATA, ("fundamentals.earnings_yield|book_to_price",), "Needs point-in-time fundamentals."),
    SubMethodCapability("multi_factor", "quality", STATUS_BLOCKED_ON_DATA, ("fundamentals.roe|leverage",), "Needs point-in-time fundamentals."),
    SubMethodCapability("multi_factor", "growth", STATUS_BLOCKED_ON_DATA, ("fundamentals.earnings_growth|revenue_growth",), "Needs point-in-time fundamentals."),
    SubMethodCapability("multi_factor", "liquidity", STATUS_BLOCKED_ON_DATA, ("volume", "amount"), "Daily bars in HistoricalBar omit volume."),
    SubMethodCapability("multi_factor", "capital_flow", STATUS_BLOCKED_ON_DATA, ("capital_flow.net_inflow",), "Needs signed capital-flow prints."),
    SubMethodCapability("statistical_arbitrage", "pairs_trading", STATUS_APPROXIMATION, ("pair_closes",), "Long-only cheap leg; shorting unsupported."),
    SubMethodCapability("statistical_arbitrage", "cointegration", STATUS_GENUINE, ("pair_closes",), "Engle-Granger residual test."),
    SubMethodCapability("statistical_arbitrage", "spread_zscore", STATUS_GENUINE, ("pair_closes",), "Residual z-score entry and exit."),
    SubMethodCapability("statistical_arbitrage", "mean_reversion", STATUS_GENUINE, ("closes",), "Single-name rolling z-score."),
    SubMethodCapability("machine_learning", "xgboost", STATUS_GENUINE, ("lagged_returns",), "Local XGBoost-style second-order boosting; not the xgboost package."),
    SubMethodCapability("machine_learning", "random_forest", STATUS_GENUINE, ("lagged_returns",), "Local bootstrap forest of depth-limited trees."),
    SubMethodCapability("machine_learning", "neural_network", STATUS_GENUINE, ("lagged_returns",), "Local numpy MLP; not a production deep-learning stack."),
    SubMethodCapability("machine_learning", "time_series_forecast", STATUS_GENUINE, ("lagged_returns",), "Walk-forward ridge forecast."),
    SubMethodCapability("trend_momentum", "trend_following", STATUS_GENUINE, ("closes",), "SMA trend state."),
    SubMethodCapability("trend_momentum", "breakout", STATUS_GENUINE, ("closes",), "Close breakout versus prior range."),
    SubMethodCapability("trend_momentum", "cross_sectional_momentum", STATUS_GENUINE, ("closes",), "Rank names by lookback return."),
    SubMethodCapability("trend_momentum", "multi_timeframe", STATUS_GENUINE, ("closes",), "Fast and slow momentum must agree."),
    SubMethodCapability("volatility", "forecasting", STATUS_GENUINE, ("closes",), "EWMA realized-volatility forecast."),
    SubMethodCapability("volatility", "risk_premium", STATUS_BLOCKED, ("implied_vol", "short_vol_instrument"), "VRP harvest needs implied vol and a short-vol instrument."),
    SubMethodCapability("volatility", "timing", STATUS_GENUINE, ("closes",), "Cut exposure when forecast vol exceeds the target."),
    SubMethodCapability("volatility", "targeting", STATUS_GENUINE, ("closes",), "Scale exposure to a volatility target."),
    SubMethodCapability("portfolio_optimization", "mean_variance", STATUS_GENUINE, ("returns",), "Long-only mean-variance with weight caps."),
    SubMethodCapability("portfolio_optimization", "risk_parity", STATUS_GENUINE, ("returns",), "Equal risk contribution."),
    SubMethodCapability("portfolio_optimization", "risk_budgeting", STATUS_GENUINE, ("returns", "risk_budget"), "Target risk contributions."),
    SubMethodCapability("portfolio_optimization", "factor_neutrality", STATUS_APPROXIMATION, ("returns", "factor_exposures"), "Neutralizes supplied factor exposures; shorting still unsupported for execution."),
    SubMethodCapability("market_microstructure", "order_books", STATUS_BLOCKED_ON_DATA, ("order_book.bids", "order_book.asks"), "Level-2 books are not in the repository feed."),
    SubMethodCapability("market_microstructure", "order_flow", STATUS_BLOCKED_ON_DATA, ("trade_ticks",), "Needs directed trade tape; algorithm is implemented against TradeTick."),
    SubMethodCapability("market_microstructure", "liquidity", STATUS_BLOCKED_ON_DATA, ("volume", "amount"), "Needs traded volume and amount."),
    SubMethodCapability("market_microstructure", "volume_distribution", STATUS_BLOCKED_ON_DATA, ("volume",), "Needs session volume."),
    SubMethodCapability("market_microstructure", "opening_auctions", STATUS_BLOCKED_ON_DATA, ("auction_fill_evidence",), "Candidate-grade auction fills need per-order allocation evidence."),
    SubMethodCapability("adaptive_reinforcement", "regime_detection", STATUS_GENUINE, ("closes",), "Volatility and return regime classifier."),
    SubMethodCapability("adaptive_reinforcement", "dynamic_allocation", STATUS_GENUINE, ("closes",), "Momentum screen plus inverse-vol allocation."),
    SubMethodCapability("adaptive_reinforcement", "strategy_selection", STATUS_GENUINE, ("regime", "family_scores"), "Select a family from regime-conditioned scores."),
    SubMethodCapability("adaptive_reinforcement", "reinforcement_learning", STATUS_APPROXIMATION, ("closes",), "Tabular Q-learning on discrete research states; not a production RL agent."),
)


def capability_map() -> dict[tuple[str, str], SubMethodCapability]:
    return {(item.family, item.method): item for item in SUBMETHOD_CAPABILITIES}


def require_capability(family: str, method: str) -> SubMethodCapability:
    item = capability_map().get((family, method))
    if item is None:
        raise ValueError(f"未知子方法{family}.{method}，禁止静默回退")
    return item


def _finite_map(values: Mapping[str, float], label: str) -> dict[str, float]:
    out = {}
    for code, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
            raise ValueError(f"{label}必须为有限数值")
        out[code] = float(value)
    if len(out) < 2:
        raise ValueError(f"{label}至少需要两只证券")
    return out


def _zscore(values: Mapping[str, float]) -> dict[str, float]:
    arr = np.array(list(values.values()), dtype=float)
    std = float(np.std(arr))
    if std <= 0:
        return {code: 0.0 for code in values}
    mean = float(np.mean(arr))
    return {code: (value - mean) / std for code, value in values.items()}


def value_scores(fundamentals: Mapping[str, FundamentalSnapshot] | None) -> dict[str, float]:
    if not fundamentals:
        raise ValueError("价值因子需要点时基本面合同：earnings_yield或book_to_price")
    raw = {}
    for code, snap in fundamentals.items():
        if not isinstance(snap, FundamentalSnapshot):
            raise TypeError("基本面输入必须为FundamentalSnapshot")
        metric = snap.earnings_yield if snap.earnings_yield is not None else snap.book_to_price
        if metric is None:
            raise ValueError(f"{code}缺少价值因子字段")
        raw[code] = float(metric)
    return _zscore(_finite_map(raw, "价值因子"))


def quality_scores(fundamentals: Mapping[str, FundamentalSnapshot] | None) -> dict[str, float]:
    if not fundamentals:
        raise ValueError("质量因子需要点时基本面合同：roe与leverage")
    raw = {}
    for code, snap in fundamentals.items():
        if snap.roe is None or snap.leverage is None:
            raise ValueError(f"{code}缺少质量因子字段")
        raw[code] = float(snap.roe) - float(snap.leverage)
    return _zscore(_finite_map(raw, "质量因子"))


def growth_scores(fundamentals: Mapping[str, FundamentalSnapshot] | None) -> dict[str, float]:
    if not fundamentals:
        raise ValueError("成长因子需要点时基本面合同：earnings_growth或revenue_growth")
    raw = {}
    for code, snap in fundamentals.items():
        metric = snap.earnings_growth if snap.earnings_growth is not None else snap.revenue_growth
        if metric is None:
            raise ValueError(f"{code}缺少成长因子字段")
        raw[code] = float(metric)
    return _zscore(_finite_map(raw, "成长因子"))


def liquidity_scores(bars: Mapping[str, VolumeBar] | None) -> dict[str, float]:
    if not bars:
        raise ValueError("流动性因子需要成交量与成交额合同")
    raw = {}
    for code, bar in bars.items():
        if bar.volume <= 0 or bar.amount <= 0 or bar.close <= 0:
            raise ValueError("流动性输入必须为正")
        raw[code] = float(bar.amount)
    return _zscore(_finite_map(raw, "流动性因子"))


def capital_flow_scores(flows: Mapping[str, CapitalFlowSnapshot] | None) -> dict[str, float]:
    if not flows:
        raise ValueError("资金流因子需要净流入合同")
    raw = {code: float(item.net_inflow) / max(float(item.turnover), 1e-8) for code, item in flows.items()}
    return _zscore(_finite_map(raw, "资金流因子"))


def composite_multi_factor_scores(
    bars,
    *,
    fundamentals: Mapping[str, FundamentalSnapshot] | None = None,
    volume_bars: Mapping[str, VolumeBar] | None = None,
    capital_flows: Mapping[str, CapitalFlowSnapshot] | None = None,
    weights: Mapping[str, float] | None = None,
) -> dict[str, float]:
    price = multi_factor_scores(bars)
    parts = {"momentum_reversal_lowvol": price}
    used = dict(weights or {"momentum_reversal_lowvol": 1.0})
    if "value" in used:
        parts["value"] = value_scores(fundamentals)
    if "quality" in used:
        parts["quality"] = quality_scores(fundamentals)
    if "growth" in used:
        parts["growth"] = growth_scores(fundamentals)
    if "liquidity" in used:
        parts["liquidity"] = liquidity_scores(volume_bars)
    if "capital_flow" in used:
        parts["capital_flow"] = capital_flow_scores(capital_flows)
    codes = set(price)
    scores = {code: 0.0 for code in codes}
    total_weight = 0.0
    for name, weight in used.items():
        if name not in parts:
            raise ValueError(f"多因子权重引用了未计算因子{name}")
        total_weight += float(weight)
        for code in codes:
            scores[code] += float(weight) * parts[name][code]
    if total_weight <= 0:
        raise ValueError("多因子权重之和必须为正")
    return {code: value / total_weight for code, value in scores.items()}


def _lag_matrix(closes: Sequence[float], lags: int = 3) -> tuple[np.ndarray, np.ndarray]:
    series = np.asarray(closes, dtype=float)
    rets = series[1:] / series[:-1] - 1.0
    if rets.size < lags + 8:
        raise ValueError("机器学习样本不足")
    rows, labels = [], []
    for index in range(lags, len(rets)):
        rows.append(rets[index - lags:index])
        labels.append(rets[index])
    return np.asarray(rows, dtype=float), np.asarray(labels, dtype=float)


def _best_stump(features: np.ndarray, residual: np.ndarray, hess: np.ndarray, lam: float):
    best = None
    n, dim = features.shape
    for feature in range(dim):
        values = np.unique(features[:, feature])
        for threshold in values[:-1]:
            left = features[:, feature] <= threshold
            right = ~left
            if not np.any(left) or not np.any(right):
                continue
            g_l, h_l = float(residual[left].sum()), float(hess[left].sum())
            g_r, h_r = float(residual[right].sum()), float(hess[right].sum())
            gain = (g_l ** 2) / (h_l + lam) + (g_r ** 2) / (h_r + lam)
            if best is None or gain > best[0]:
                best = (gain, feature, float(threshold), g_l / (h_l + lam), g_r / (h_r + lam))
    if best is None:
        raise ValueError("梯度提升无法分裂当前样本")
    return best


def fit_gradient_boosting(closes: Sequence[float], *, rounds: int = 8, lam: float = 1.0, eta: float = 0.3):
    features, labels = _lag_matrix(closes)
    pred = np.zeros(len(labels))
    trees = []
    for _ in range(rounds):
        residual = labels - pred
        hess = np.ones(len(labels))
        gain, feature, threshold, left_w, right_w = _best_stump(features, residual, hess, lam)
        _ = gain
        trees.append((feature, threshold, left_w, right_w))
        update = np.where(features[:, feature] <= threshold, left_w, right_w)
        pred = pred + eta * update
    return tuple(trees), eta


def predict_gradient_boosting(model, closes: Sequence[float]) -> float:
    trees, eta = model
    features, _labels = _lag_matrix(closes)
    latest = features[-1]
    score = 0.0
    for feature, threshold, left_w, right_w in trees:
        score += eta * (left_w if latest[feature] <= threshold else right_w)
    return float(score)


def fit_random_forest(closes: Sequence[float], *, trees: int = 9, seed: int = 7):
    features, labels = _lag_matrix(closes)
    rng = np.random.default_rng(seed)
    forest = []
    n = len(labels)
    for _ in range(trees):
        idx = rng.integers(0, n, size=n)
        sample_x, sample_y = features[idx], labels[idx]
        feature = int(rng.integers(0, sample_x.shape[1]))
        threshold = float(np.median(sample_x[:, feature]))
        left = sample_y[sample_x[:, feature] <= threshold]
        right = sample_y[sample_x[:, feature] > threshold]
        forest.append((
            feature, threshold,
            float(left.mean()) if len(left) else 0.0,
            float(right.mean()) if len(right) else 0.0,
        ))
    return tuple(forest)


def predict_random_forest(forest, closes: Sequence[float]) -> float:
    features, _ = _lag_matrix(closes)
    latest = features[-1]
    votes = [
        left if latest[feature] <= threshold else right
        for feature, threshold, left, right in forest
    ]
    return float(np.mean(votes))


def fit_mlp(closes: Sequence[float], *, hidden: int = 6, epochs: int = 40, lr: float = 0.05, seed: int = 3):
    features, labels = _lag_matrix(closes)
    rng = np.random.default_rng(seed)
    w1 = rng.normal(0, 0.2, size=(features.shape[1], hidden))
    b1 = np.zeros(hidden)
    w2 = rng.normal(0, 0.2, size=(hidden,))
    b2 = 0.0
    for _ in range(epochs):
        hidden_raw = features @ w1 + b1
        hidden_act = np.tanh(hidden_raw)
        pred = hidden_act @ w2 + b2
        err = pred - labels
        grad_w2 = hidden_act.T @ err / len(labels)
        grad_b2 = float(err.mean())
        hidden_grad = np.outer(err, w2) * (1 - hidden_act ** 2)
        w2 -= lr * grad_w2
        b2 -= lr * grad_b2
        w1 -= lr * (features.T @ hidden_grad) / len(labels)
        b1 -= lr * hidden_grad.mean(axis=0)
    return w1, b1, w2, b2


def predict_mlp(model, closes: Sequence[float]) -> float:
    w1, b1, w2, b2 = model
    features, _ = _lag_matrix(closes)
    hidden = np.tanh(features[-1] @ w1 + b1)
    return float(hidden @ w2 + b2)


def ml_forecast(method: str, closes: Sequence[float]) -> float:
    if method == "time_series_forecast":
        return ml_statistical_forecast(closes)
    if method == "xgboost":
        return predict_gradient_boosting(fit_gradient_boosting(closes), closes)
    if method == "random_forest":
        return predict_random_forest(fit_random_forest(closes), closes)
    if method == "neural_network":
        return predict_mlp(fit_mlp(closes), closes)
    raise ValueError(f"未知机器学习子方法{method}")


def cross_sectional_momentum(closes_by_code: Mapping[str, Sequence[float]], lookback: int = 20) -> dict[str, float]:
    raw = {}
    for code, closes in closes_by_code.items():
        series = np.asarray(closes, dtype=float)
        if series.size <= lookback:
            raise ValueError("截面动量样本不足")
        raw[code] = float(series[-1] / series[-lookback - 1] - 1.0)
    return raw


def multi_timeframe_signal(closes: Sequence[float], fast: int = 5, slow: int = 20) -> int:
    series = np.asarray(closes, dtype=float)
    if series.size <= slow:
        raise ValueError("多周期动量样本不足")
    fast_ret = series[-1] / series[-fast - 1] - 1.0
    slow_ret = series[-1] / series[-slow - 1] - 1.0
    if fast_ret > 0 and slow_ret > 0:
        return 1
    if fast_ret < 0 and slow_ret < 0:
        return -1
    return 0


def ewma_volatility(closes: Sequence[float], lam: float = 0.94) -> float:
    series = np.asarray(closes, dtype=float)
    rets = series[1:] / series[:-1] - 1.0
    if rets.size < 5:
        raise ValueError("波动率预测样本不足")
    var = float(rets[0] ** 2)
    for value in rets[1:]:
        var = lam * var + (1 - lam) * float(value ** 2)
    return sqrt(var)


def volatility_target_exposure(closes: Sequence[float], target_vol: float = 0.01) -> float:
    forecast = ewma_volatility(closes)
    if forecast <= 0:
        return 0.0
    return float(min(1.0, target_vol / forecast))


def volatility_timing_exposure(closes: Sequence[float], target_vol: float = 0.015) -> float:
    return 1.0 if ewma_volatility(closes) <= target_vol else 0.25


def mean_variance_weights(returns: np.ndarray, expected: np.ndarray, *, risk_aversion: float = 3.0,
                          max_weight: float = 0.6) -> np.ndarray:
    cov = np.cov(returns, rowvar=False, ddof=0)
    if cov.ndim == 0:
        cov = np.array([[float(cov)]])
    n = cov.shape[0]
    weights = np.full(n, 1.0 / n)
    step = 0.2 / (float(np.linalg.norm(cov, ord=2)) + 1e-8)
    for _ in range(300):
        gradient = -expected + risk_aversion * (cov @ weights)
        weights = weights - step * gradient
        weights = np.clip(weights, 0.0, max_weight)
        total = float(weights.sum())
        if total <= 0:
            weights = np.full(n, 1.0 / n)
        else:
            weights = weights / total
            weights = np.clip(weights, 0.0, max_weight)
            weights = weights / max(float(weights.sum()), 1e-12)
    return weights


def risk_parity_weights(returns: np.ndarray, *, max_iter: int = 200) -> np.ndarray:
    cov = np.cov(returns, rowvar=False, ddof=0)
    if cov.ndim == 0:
        cov = np.array([[float(cov)]])
    n = cov.shape[0]
    weights = np.full(n, 1.0 / n)
    for _ in range(max_iter):
        port_vol = sqrt(float(weights @ cov @ weights)) + 1e-12
        mrc = cov @ weights / port_vol
        rc = weights * mrc
        target = port_vol / n
        weights = weights * (target / np.maximum(rc, 1e-12))
        weights = np.clip(weights, 1e-6, None)
        weights = weights / weights.sum()
    return weights


def risk_budget_weights(returns: np.ndarray, budget: Sequence[float]) -> np.ndarray:
    budget_arr = np.asarray(budget, dtype=float)
    if np.any(budget_arr <= 0) or abs(float(budget_arr.sum()) - 1.0) > 1e-8:
        raise ValueError("风险预算必须为正且和为1")
    cov = np.cov(returns, rowvar=False, ddof=0)
    if cov.ndim == 0:
        cov = np.array([[float(cov)]])
    weights = budget_arr.copy()
    for _ in range(200):
        port_vol = sqrt(float(weights @ cov @ weights)) + 1e-12
        rc = weights * (cov @ weights / port_vol)
        rc = rc / max(float(rc.sum()), 1e-12)
        weights = weights * (budget_arr / np.maximum(rc, 1e-12))
        weights = np.clip(weights, 1e-6, None)
        weights = weights / weights.sum()
    return weights


def factor_neutral_weights(base_weights: Sequence[float], exposures: np.ndarray) -> np.ndarray:
    weights = np.asarray(base_weights, dtype=float)
    factors = np.asarray(exposures, dtype=float)
    if factors.ndim != 2 or factors.shape[0] != weights.size:
        raise ValueError("因子暴露矩阵维度无效")
    gram = factors.T @ factors + 1e-8 * np.eye(factors.shape[1])
    adjustment = factors @ np.linalg.solve(gram, factors.T @ weights)
    neutral = weights - adjustment
    if np.allclose(neutral, 0):
        raise ValueError("因子中性化后权重退化")
    return neutral


def order_book_imbalance(book: OrderBookSnapshot | None) -> float:
    if book is None or not book.bids or not book.asks:
        raise ValueError("盘口失衡需要Level-2买卖档合同")
    if not book.source.strip():
        raise ValueError("盘口快照必须注明来源")
    bid = sum(level.size for level in book.bids)
    ask = sum(level.size for level in book.asks)
    if bid + ask <= 0:
        raise ValueError("盘口深度必须为正")
    return (bid - ask) / (bid + ask)


def order_flow_imbalance(ticks: Sequence[TradeTick] | None) -> float:
    if not ticks:
        raise ValueError("订单流需要带方向的逐笔成交合同")
    snapshot = analyze_trade_flow(ticks)
    if snapshot.signed_imbalance is None:
        raise ValueError("没有可确认方向的成交，订单流不可用")
    return float(snapshot.signed_imbalance)


def volume_distribution(volumes: Sequence[float] | None, bins: int = 4) -> tuple[float, ...]:
    if not volumes:
        raise ValueError("成交量分布需要成交量序列")
    arr = np.asarray(volumes, dtype=float)
    if np.any(arr < 0):
        raise ValueError("成交量不能为负")
    hist, _ = np.histogram(arr, bins=bins)
    total = float(hist.sum())
    if total <= 0:
        raise ValueError("成交量分布总和必须为正")
    return tuple(float(value / total) for value in hist)


def liquidity_capacity(amount: float, participation: float = 0.1) -> float:
    if amount <= 0 or not 0 < participation <= 1:
        raise ValueError("流动性容量参数无效")
    return float(amount * participation)


def select_strategy_for_regime(regime: str, family_scores: Mapping[str, float]) -> str:
    if not family_scores:
        raise ValueError("策略选择需要各族得分")
    preferred = {
        "risk_on": ("trend_momentum", "multi_factor", "machine_learning"),
        "risk_off": ("volatility", "portfolio_optimization", "adaptive_reinforcement"),
        "high_vol": ("volatility", "portfolio_optimization"),
        "neutral": ("multi_factor", "statistical_arbitrage"),
    }.get(regime)
    if preferred is None:
        raise ValueError("未知市场状态，禁止静默选择策略")
    eligible = {name: family_scores[name] for name in preferred if name in family_scores}
    if not eligible:
        raise ValueError("当前状态下没有可选择的策略族得分")
    return max(eligible, key=lambda name: (eligible[name], name))


def tabular_q_policy(closes: Sequence[float], *, episodes: int = 12, seed: int = 5) -> dict[tuple[int, int], int]:
    series = np.asarray(closes, dtype=float)
    rets = series[1:] / series[:-1] - 1.0
    if rets.size < 20:
        raise ValueError("强化学习样本不足")
    rng = np.random.default_rng(seed)
    q = {(state, pos): np.zeros(3) for state in (0, 1) for pos in (0, 1)}
    for _ in range(episodes):
        position = 0
        for index in range(5, len(rets) - 1):
            state = 1 if rets[index - 5:index].mean() > 0 else 0
            action = int(rng.integers(0, 3)) if rng.random() < 0.2 else int(np.argmax(q[(state, position)]))
            next_pos = 1 if action == 1 else 0 if action == 2 else position
            reward = next_pos * float(rets[index])
            next_state = 1 if rets[index - 4:index + 1].mean() > 0 else 0
            q[(state, position)][action] += 0.3 * (
                reward + 0.9 * float(np.max(q[(next_state, next_pos)])) - q[(state, position)][action]
            )
            position = next_pos
    return {key: int(np.argmax(values)) for key, values in q.items()}


def evaluate_submethod(family: str, method: str, **payload):
    """Run one sub-method or fail with its declared contract."""
    cap = require_capability(family, method)
    if family == "multi_factor" and method in {"momentum", "reversal"}:
        return multi_factor_scores(payload["bars"])
    if family == "multi_factor" and method == "value":
        return value_scores(payload.get("fundamentals"))
    if family == "multi_factor" and method == "quality":
        return quality_scores(payload.get("fundamentals"))
    if family == "multi_factor" and method == "growth":
        return growth_scores(payload.get("fundamentals"))
    if family == "multi_factor" and method == "liquidity":
        return liquidity_scores(payload.get("volume_bars"))
    if family == "multi_factor" and method == "capital_flow":
        return capital_flow_scores(payload.get("capital_flows"))
    if family == "statistical_arbitrage" and method == "cointegration":
        return estimate_engle_granger(payload["left"], payload["right"])
    if family == "statistical_arbitrage" and method == "spread_zscore":
        estimate = estimate_engle_granger(payload["left"], payload["right"])
        residual = np.asarray(estimate.residuals)
        std = float(np.std(residual))
        return 0.0 if std <= 0 else float((residual[-1] - residual.mean()) / std)
    if family == "machine_learning":
        return ml_forecast(method, payload["closes"])
    if family == "trend_momentum" and method == "cross_sectional_momentum":
        return cross_sectional_momentum(payload["closes_by_code"], payload.get("lookback", 20))
    if family == "trend_momentum" and method == "multi_timeframe":
        return multi_timeframe_signal(payload["closes"])
    if family == "volatility" and method == "forecasting":
        return ewma_volatility(payload["closes"])
    if family == "volatility" and method == "risk_premium":
        if "implied_vol" not in payload or "realized_vol" not in payload:
            raise ValueError("波动率风险溢价需要隐含波动率合同")
        premium = compute_volatility_risk_premium(payload["implied_vol"], payload["realized_vol"])
        raise ValueError(f"已计算VRP={premium:.6f}；收割需要卖波工具，子方法保持阻断")
    if family == "volatility" and method == "timing":
        return volatility_timing_exposure(payload["closes"])
    if family == "volatility" and method == "targeting":
        return volatility_target_exposure(payload["closes"])
    if family == "portfolio_optimization" and method == "mean_variance":
        return mean_variance_weights(payload["returns"], payload["expected"])
    if family == "portfolio_optimization" and method == "risk_parity":
        return risk_parity_weights(payload["returns"])
    if family == "portfolio_optimization" and method == "risk_budgeting":
        return risk_budget_weights(payload["returns"], payload["budget"])
    if family == "portfolio_optimization" and method == "factor_neutrality":
        return factor_neutral_weights(payload["weights"], payload["exposures"])
    if family == "market_microstructure" and method == "order_books":
        return order_book_imbalance(payload.get("book"))
    if family == "market_microstructure" and method == "order_flow":
        return order_flow_imbalance(payload.get("ticks"))
    if family == "market_microstructure" and method == "volume_distribution":
        return volume_distribution(payload.get("volumes"))
    if family == "market_microstructure" and method == "liquidity":
        return liquidity_capacity(payload["amount"])
    if family == "adaptive_reinforcement" and method == "regime_detection":
        return classify_regime(payload["bars"])
    if family == "adaptive_reinforcement" and method == "dynamic_allocation":
        return dynamic_allocation_weights(payload["bars"])
    if family == "adaptive_reinforcement" and method == "strategy_selection":
        return select_strategy_for_regime(payload["regime"], payload["family_scores"])
    if family == "adaptive_reinforcement" and method == "reinforcement_learning":
        return tabular_q_policy(payload["closes"])
    if cap.status in {STATUS_BLOCKED, STATUS_BLOCKED_ON_DATA} and method not in {
        "value", "quality", "growth", "liquidity", "capital_flow", "order_books",
        "order_flow", "volume_distribution", "risk_premium",
    }:
        raise ValueError(f"{family}.{method}当前不可运行：{cap.notes}")
    raise ValueError(f"{family}.{method}尚未接入评估入口")


# Re-export helpers used by research orchestration without creating a second stack.
__all__ = [
    "EIGHT_FAMILIES", "SUBMETHOD_CAPABILITIES", "DEPENDENCY_CHOICE",
    "evaluate_submethod", "capability_map", "composite_multi_factor_scores",
]

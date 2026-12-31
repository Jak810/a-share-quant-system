"""Family-specific A-share research algorithms for the shared backtest path.

Each catalogued family has its own conversion parameters and signal logic.
Unsupported families fail explicitly. Cash-equity paper accounting cannot short,
so hedged statistical-arbitrage and market-neutral books are reported as
long-only approximations rather than genuine hedged implementations.
Volatility-risk-premium harvesting requires implied volatility and a short-vol
instrument; low realized-volatility stock selection is not treated as VRP.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from inspect import signature
from math import isfinite, sqrt
from typing import Iterable, Mapping, Sequence

import numpy as np

from .backtest import BacktestOrder, HistoricalBar
from .ledger import Side
from .signals import (
    close_breakout_orders, mean_reversion_orders, sma_crossover_orders,
    time_series_momentum_orders,
)


FAMILY_STATUS_GENUINE = "genuine"
FAMILY_STATUS_LONG_ONLY = "long_only_approximation"
FAMILY_STATUS_BLOCKED = "blocked"

FAMILY_ALIASES = {
    "factor": "multi_factor",
}

FAMILY_IMPLEMENTATION_STATUS = {
    "momentum": FAMILY_STATUS_GENUINE,
    "trend": FAMILY_STATUS_GENUINE,
    "mean_reversion": FAMILY_STATUS_GENUINE,
    "statistical_arbitrage": FAMILY_STATUS_LONG_ONLY,
    "multi_factor": FAMILY_STATUS_GENUINE,
    "market_neutral": FAMILY_STATUS_LONG_ONLY,
    "volatility_risk_premium": FAMILY_STATUS_BLOCKED,
    "ml_statistical": FAMILY_STATUS_GENUINE,
    "portfolio_optimization": FAMILY_STATUS_GENUINE,
    "dynamic_allocation": FAMILY_STATUS_GENUINE,
    "regime_detection": FAMILY_STATUS_GENUINE,
    "ensemble": FAMILY_STATUS_GENUINE,
    "machine_learning": FAMILY_STATUS_GENUINE,
    "trend_momentum": FAMILY_STATUS_GENUINE,
    "volatility": FAMILY_STATUS_GENUINE,
    "market_microstructure": FAMILY_STATUS_BLOCKED,
    "adaptive_reinforcement": FAMILY_STATUS_GENUINE,
}

FAMILY_LIMITATIONS = {
    "statistical_arbitrage": (
        "Engle-Granger residual z-score is implemented, but the paper ledger "
        "cannot short the rich leg, so execution is a long-only approximation."
    ),
    "market_neutral": (
        "Beta-neutral long/short weights are computed for research, but cash "
        "equity accounting cannot short, so executable orders are long-only."
    ),
    "volatility_risk_premium": (
        "VRP is implied minus realized volatility. Harvesting it needs option "
        "or short-vol instruments that this system does not support."
    ),
    "multi_factor": "Price-derived momentum, reversal and low-volatility factors only.",
    "ml_statistical": "Walk-forward linear model; not a deep or production ML stack.",
    "portfolio_optimization": "Long-only minimum-variance optimizer with weight caps.",
    "dynamic_allocation": "Momentum screen plus inverse-volatility risk allocation.",
    "regime_detection": "Universe volatility and return regime classifier.",
    "ensemble": "Majority vote across independent family signals.",
}

FAMILY_DEFAULT_PARAMETERS: dict[str, dict] = {
    "momentum": {"lookback": 20, "quantity": 100},
    "trend": {"fast_window": 5, "slow_window": 20, "quantity": 100},
    "mean_reversion": {"lookback": 20, "entry_z": 1.5, "exit_z": 0.0, "quantity": 100},
    "statistical_arbitrage": {
        "lookback": 20, "entry_z": 1.5, "exit_z": 0.25,
        "coint_tstat": -2.86, "quantity": 100, "require_hedge": False,
    },
    "multi_factor": {
        "momentum_lookback": 20, "reversal_lookback": 5, "vol_lookback": 20,
        "momentum_weight": 0.4, "reversal_weight": 0.3, "low_vol_weight": 0.3,
        "top_n": 1, "quantity": 100,
    },
    "market_neutral": {
        "lookback": 20, "top_n": 1, "quantity": 100, "require_neutrality": False,
    },
    "volatility_risk_premium": {"lookback": 20},
    "ml_statistical": {
        "lookback": 12, "feature_lags": 3, "quantity": 100, "ridge": 1e-6,
    },
    "portfolio_optimization": {
        "lookback": 20, "max_weight": 0.6, "capital": 100000.0, "shrinkage": 0.2,
    },
    "dynamic_allocation": {
        "lookback": 20, "capital": 100000.0, "target_exposure": 0.9, "max_weight": 0.6,
    },
    "regime_detection": {
        "lookback": 10, "vol_threshold": 0.02, "quantity": 100,
    },
    "ensemble": {"min_votes": 2, "quantity": 100},
    "machine_learning": {
        "lookback": 12, "feature_lags": 3, "quantity": 100, "ridge": 1e-6,
        "method": "time_series_forecast",
    },
    "trend_momentum": {"fast": 5, "slow": 20, "quantity": 100, "method": "multi_timeframe"},
    "volatility": {"lookback": 20, "target_vol": 0.015, "quantity": 100, "method": "targeting"},
    "market_microstructure": {"method": "order_flow"},
    "adaptive_reinforcement": {
        "lookback": 10, "vol_threshold": 0.02, "quantity": 100, "method": "regime_detection",
    },
}


@dataclass(frozen=True)
class CointegrationEstimate:
    hedge_ratio: float
    intercept: float
    df_tstat: float
    cointegrated: bool
    residuals: tuple[float, ...]


@dataclass(frozen=True)
class NeutralBook:
    weights: dict[str, float]
    market_beta: float
    dollar_net: float
    hedged: bool


def canonicalize_family(family: str) -> str:
    if not isinstance(family, str) or not family.strip() or family != family.strip():
        raise ValueError("策略族名称必须为规范的非空字符串")
    canonical = FAMILY_ALIASES.get(family, family)
    if canonical not in FAMILY_IMPLEMENTATION_STATUS:
        raise ValueError(f"策略族{family}没有本地实现，禁止静默回退到其他策略族")
    return canonical


def family_status(family: str) -> str:
    return FAMILY_IMPLEMENTATION_STATUS[canonicalize_family(family)]


def _group(bars: Iterable[HistoricalBar]) -> dict[str, list[HistoricalBar]]:
    grouped: dict[str, list[HistoricalBar]] = defaultdict(list)
    for bar in bars:
        if not isinstance(bar, HistoricalBar):
            raise TypeError("bars只能包含HistoricalBar")
        grouped[bar.code].append(bar)
    for code, history in grouped.items():
        history.sort(key=lambda item: item.timestamp)
        if any(history[i].timestamp == history[i + 1].timestamp for i in range(len(history) - 1)):
            raise ValueError(f"{code}存在重复交易日K线")
    if not grouped:
        raise ValueError("bars不能为空")
    return dict(grouped)


def _aligned_closes(grouped: Mapping[str, Sequence[HistoricalBar]]) -> tuple[list, dict[str, np.ndarray]]:
    common = None
    by_code_time: dict[str, dict] = {}
    for code, history in grouped.items():
        stamps = [bar.timestamp for bar in history]
        by_code_time[code] = {bar.timestamp: bar.close for bar in history}
        common = set(stamps) if common is None else common.intersection(stamps)
    if not common:
        raise ValueError("证券没有重叠交易日")
    stamps = sorted(common)
    closes = {
        code: np.array([by_code_time[code][stamp] for stamp in stamps], dtype=float)
        for code in grouped
    }
    return stamps, closes


def _returns(closes: np.ndarray) -> np.ndarray:
    return closes[1:] / closes[:-1] - 1.0


_ORDER_SEQ = 0


def _order(code: str, side: Side, stamp, family: str, quantity: int) -> BacktestOrder:
    """Build a backtest order ID that stays unique when two signals share a timestamp."""
    global _ORDER_SEQ
    if quantity <= 0 or quantity % 100:
        raise ValueError("订单数量必须为正数且为100股整数倍")
    _ORDER_SEQ += 1
    return BacktestOrder(
        order_id=f"{family}-{code}-{stamp.strftime('%Y%m%dT%H%M%S%f')}-{side.value}-{_ORDER_SEQ}",
        code=code, side=side, quantity=quantity, signal_at=stamp, source=family,
    )


def _lots_from_weight(weight: float, price: float, capital: float) -> int:
    if weight <= 0 or price <= 0 or capital <= 0:
        return 0
    raw = int((capital * weight) / price)
    return (raw // 100) * 100


def _ols(y: np.ndarray, x: np.ndarray) -> tuple[float, float, np.ndarray]:
    design = np.column_stack([np.ones(len(x)), x])
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    fitted = design @ coef
    return float(coef[0]), float(coef[1]), y - fitted


def dickey_fuller_tstat(residuals: Sequence[float]) -> float:
    series = np.asarray(residuals, dtype=float)
    if series.size < 8:
        raise ValueError("Dickey-Fuller检验需要足够残差")
    lagged = series[:-1]
    delta = np.diff(series)
    intercept, gamma, resid = _ols(delta, lagged)
    dof = max(len(delta) - 2, 1)
    sigma2 = float(np.sum(resid ** 2) / dof)
    x = lagged - lagged.mean()
    denom = float(np.sum(x ** 2))
    if denom <= 0 or sigma2 <= 0:
        return 0.0
    se = sqrt(sigma2 / denom)
    _ = intercept
    return float(gamma / se)


def estimate_engle_granger(
    left_closes: Sequence[float], right_closes: Sequence[float], *, tstat_threshold: float = -2.86,
) -> CointegrationEstimate:
    left = np.log(np.asarray(left_closes, dtype=float))
    right = np.log(np.asarray(right_closes, dtype=float))
    if left.size != right.size or left.size < 12:
        raise ValueError("协整估计需要对齐且足够长的价格序列")
    intercept, hedge_ratio, residuals = _ols(left, right)
    tstat = dickey_fuller_tstat(residuals)
    return CointegrationEstimate(
        hedge_ratio=hedge_ratio, intercept=intercept, df_tstat=tstat,
        cointegrated=tstat <= tstat_threshold, residuals=tuple(float(v) for v in residuals),
    )


def statistical_arbitrage_hedge_plan(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, entry_z: float = 1.5,
    coint_tstat: float = -2.86,
) -> dict:
    """Return the genuine long/short pairs plan; execution may still be blocked."""
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("统计套利至少需要两只证券")
    stamps, closes = _aligned_closes(grouped)
    codes = sorted(closes)
    left, right = closes[codes[0]], closes[codes[1]]
    if len(stamps) <= lookback:
        raise ValueError("统计套利样本不足")
    estimate = estimate_engle_granger(left[-lookback:], right[-lookback:], tstat_threshold=coint_tstat)
    spread = estimate.residuals
    mean = float(np.mean(spread))
    std = float(np.std(spread))
    zscore = 0.0 if std <= 0 else (spread[-1] - mean) / std
    plan = {
        "codes": codes[:2],
        "hedge_ratio": estimate.hedge_ratio,
        "df_tstat": estimate.df_tstat,
        "cointegrated": estimate.cointegrated,
        "zscore": zscore,
        "long": None,
        "short": None,
        "limitation": FAMILY_LIMITATIONS["statistical_arbitrage"],
    }
    if estimate.cointegrated and zscore <= -entry_z:
        plan["long"], plan["short"] = codes[0], codes[1]
    elif estimate.cointegrated and zscore >= entry_z:
        plan["long"], plan["short"] = codes[1], codes[0]
    return plan


def statistical_arbitrage_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, entry_z: float = 1.5,
    exit_z: float = 0.25, coint_tstat: float = -2.86, quantity: int = 100,
    require_hedge: bool = False,
) -> tuple[BacktestOrder, ...]:
    """Cointegration residual z-score pairs trading.

    Genuine pairs execution is long the cheap residual and short the rich
    residual. Because short sales are unsupported, the default path buys only
    the cheap leg and records that limitation. require_hedge=True fails closed.
    """
    if require_hedge:
        raise ValueError(
            "统计套利完整对冲需要融券做空，当前纸面账本不支持；"
            "不得把只做多滞后腿宣称为完整配对交易"
        )
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("统计套利至少需要两只证券")
    stamps, closes = _aligned_closes(grouped)
    codes = sorted(closes)
    left, right = closes[codes[0]], closes[codes[1]]
    if len(stamps) <= lookback:
        raise ValueError("统计套利样本不足")
    orders: list[BacktestOrder] = []
    active: str | None = None
    for index in range(lookback, len(stamps)):
        estimate = estimate_engle_granger(
            left[index - lookback + 1:index + 1], right[index - lookback + 1:index + 1],
            tstat_threshold=coint_tstat,
        )
        spread = np.asarray(estimate.residuals)
        std = float(np.std(spread))
        zscore = 0.0 if std <= 0 else (spread[-1] - float(np.mean(spread))) / std
        stamp = stamps[index]
        if not estimate.cointegrated:
            if active is not None:
                orders.append(_order(active, Side.SELL, stamp, "statarb", quantity))
                active = None
            continue
        if active is None and zscore <= -entry_z:
            orders.append(_order(codes[0], Side.BUY, stamp, "statarb", quantity))
            active = codes[0]
        elif active is None and zscore >= entry_z:
            orders.append(_order(codes[1], Side.BUY, stamp, "statarb", quantity))
            active = codes[1]
        elif active is not None and abs(zscore) <= exit_z:
            orders.append(_order(active, Side.SELL, stamp, "statarb", quantity))
            active = None
    return tuple(orders)


def _cross_section_z(values: Mapping[str, float]) -> dict[str, float]:
    arr = np.array(list(values.values()), dtype=float)
    std = float(np.std(arr))
    if std <= 0:
        return {code: 0.0 for code in values}
    mean = float(np.mean(arr))
    return {code: (value - mean) / std for code, value in values.items()}


def multi_factor_scores(
    bars: Iterable[HistoricalBar], *, momentum_lookback: int = 20, reversal_lookback: int = 5,
    vol_lookback: int = 20, momentum_weight: float = 0.4, reversal_weight: float = 0.3,
    low_vol_weight: float = 0.3,
) -> dict[str, float]:
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("多因子截面至少需要两只证券")
    stamps, closes = _aligned_closes(grouped)
    need = max(momentum_lookback, reversal_lookback, vol_lookback) + 1
    if len(stamps) < need:
        raise ValueError("多因子样本不足")
    momentum, reversal, low_vol = {}, {}, {}
    for code, series in closes.items():
        momentum[code] = float(series[-1] / series[-momentum_lookback - 1] - 1.0)
        reversal[code] = float(-(series[-1] / series[-reversal_lookback - 1] - 1.0))
        rets = _returns(series[-vol_lookback - 1:])
        low_vol[code] = float(-np.sqrt(np.mean(rets ** 2)))
    zm, zr, zv = _cross_section_z(momentum), _cross_section_z(reversal), _cross_section_z(low_vol)
    return {
        code: momentum_weight * zm[code] + reversal_weight * zr[code] + low_vol_weight * zv[code]
        for code in closes
    }


def multi_factor_orders(
    bars: Iterable[HistoricalBar], *, momentum_lookback: int = 20, reversal_lookback: int = 5,
    vol_lookback: int = 20, momentum_weight: float = 0.4, reversal_weight: float = 0.3,
    low_vol_weight: float = 0.3, top_n: int = 1, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Hold the top composite of momentum, short-term reversal and low volatility."""
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    need = max(momentum_lookback, reversal_lookback, vol_lookback) + 1
    orders: list[BacktestOrder] = []
    held: set[str] = set()
    history_bars = {code: {bar.timestamp: bar for bar in grouped[code]} for code in grouped}
    for index in range(need - 1, len(stamps)):
        window_bars = []
        for code, history in grouped.items():
            window_bars.extend(bar for bar in history if bar.timestamp <= stamps[index])
        scores = multi_factor_scores(
            window_bars, momentum_lookback=momentum_lookback, reversal_lookback=reversal_lookback,
            vol_lookback=vol_lookback, momentum_weight=momentum_weight,
            reversal_weight=reversal_weight, low_vol_weight=low_vol_weight,
        )
        winners = [code for code, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:top_n]]
        target = set(winners)
        stamp = stamps[index]
        for code in sorted(held - target):
            orders.append(_order(code, Side.SELL, stamp, "multifactor", quantity))
        for code in sorted(target - held):
            orders.append(_order(code, Side.BUY, stamp, "multifactor", quantity))
        held = target
        _ = history_bars, closes
    return tuple(orders)


def _market_betas(closes: Mapping[str, np.ndarray], lookback: int) -> dict[str, float]:
    stacked = np.vstack([_returns(series[-(lookback + 1):]) for series in closes.values()])
    market = stacked.mean(axis=0)
    var_m = float(np.var(market))
    betas = {}
    for code, series in closes.items():
        rets = _returns(series[-(lookback + 1):])
        if var_m <= 0:
            betas[code] = 1.0
        else:
            betas[code] = float(np.cov(rets, market, ddof=0)[0, 1] / var_m)
    return betas


def market_neutral_weights(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, hedged: bool = True,
) -> NeutralBook:
    grouped = _group(bars)
    if len(grouped) < 2:
        raise ValueError("市场中性至少需要两只证券")
    stamps, closes = _aligned_closes(grouped)
    if len(stamps) <= lookback:
        raise ValueError("市场中性样本不足")
    betas = _market_betas(closes, lookback)
    residual = {}
    market = float(np.mean([
        series[-1] / series[-lookback - 1] - 1.0 for series in closes.values()
    ]))
    for code, series in closes.items():
        raw = float(series[-1] / series[-lookback - 1] - 1.0)
        residual[code] = raw - betas[code] * market
    ranked = sorted(residual, key=lambda code: (-residual[code], code))
    long_code, short_code = ranked[0], ranked[-1]
    if hedged:
        beta_long = max(betas[long_code], 1e-6)
        beta_short = max(betas[short_code], 1e-6)
        long_w = 0.5
        short_w = -0.5 * (beta_long / beta_short)
        weights = {code: 0.0 for code in closes}
        weights[long_code] = long_w
        weights[short_code] = short_w
    else:
        weights = {code: 0.0 for code in closes}
        weights[long_code] = 1.0
    market_beta = float(sum(weights[code] * betas[code] for code in weights))
    dollar_net = float(sum(weights.values()))
    return NeutralBook(weights=weights, market_beta=market_beta, dollar_net=dollar_net, hedged=hedged)


def market_neutral_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, top_n: int = 1, quantity: int = 100,
    require_neutrality: bool = False,
) -> tuple[BacktestOrder, ...]:
    """Residual-momentum book. Genuine neutrality requires shorting the hedge leg."""
    if require_neutrality:
        raise ValueError(
            "市场中性完整实现需要对冲空头以把市场beta压到接近0；"
            "当前纸面账本不支持融券，禁止把只做多残差动量宣称为市场中性"
        )
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    orders: list[BacktestOrder] = []
    held: set[str] = set()
    for index in range(lookback, len(stamps)):
        window = {
            code: [bar for bar in grouped[code] if bar.timestamp <= stamps[index]]
            for code in grouped
        }
        flat = [bar for history in window.values() for bar in history]
        book = market_neutral_weights(flat, lookback=lookback, hedged=False)
        target = {
            code for code, weight in sorted(book.weights.items(), key=lambda item: (-item[1], item[0]))
            if weight > 0
        }
        target = set(list(sorted(target))[:top_n])
        stamp = stamps[index]
        for code in sorted(held - target):
            orders.append(_order(code, Side.SELL, stamp, "mktneutral", quantity))
        for code in sorted(target - held):
            orders.append(_order(code, Side.BUY, stamp, "mktneutral", quantity))
        held = target
        _ = closes
    return tuple(orders)


def compute_volatility_risk_premium(implied_vol: float, realized_vol: float) -> float:
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) or v < 0
           for v in (implied_vol, realized_vol)):
        raise ValueError("隐含波动率和实现波动率必须为非负有限数值")
    return float(implied_vol) - float(realized_vol)


def realized_volatility(closes: Sequence[float], lookback: int = 20) -> float:
    series = np.asarray(closes, dtype=float)
    if series.size <= lookback:
        raise ValueError("实现波动率样本不足")
    rets = _returns(series[-(lookback + 1):])
    return float(np.sqrt(np.mean(rets ** 2)))


def volatility_risk_premium_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20,
    implied_vol: Mapping[str, float] | None = None,
) -> tuple[BacktestOrder, ...]:
    """VRP harvesting is blocked without implied vol and a short-vol instrument."""
    grouped = _group(bars)
    _ = lookback
    if not implied_vol:
        raise ValueError(
            "波动率风险溢价需要隐含波动率；禁止用最低实现波动选股冒充VRP"
        )
    missing = [code for code in grouped if code not in implied_vol]
    if missing:
        raise ValueError("缺少隐含波动率:" + ",".join(sorted(missing)))
    premiums = {}
    stamps, closes = _aligned_closes(grouped)
    for code, series in closes.items():
        premiums[code] = compute_volatility_risk_premium(
            float(implied_vol[code]), realized_volatility(series, lookback=min(lookback, len(stamps) - 1)),
        )
    raise ValueError(
        "已计算波动率风险溢价"
        + ",".join(f"{code}={premiums[code]:.6f}" for code in sorted(premiums))
        + "；收割VRP需要卖出波动率或期权工具，当前现金股票账本不支持，策略族保持阻断"
    )


def _ridge_fit(features: np.ndarray, target: np.ndarray, ridge: float) -> np.ndarray:
    xtx = features.T @ features + ridge * np.eye(features.shape[1])
    return np.linalg.solve(xtx, features.T @ target)


def ml_statistical_forecast(
    closes: Sequence[float], *, lookback: int = 12, feature_lags: int = 3, ridge: float = 1e-6,
) -> float:
    series = np.asarray(closes, dtype=float)
    rets = _returns(series)
    if rets.size < lookback + feature_lags + 1:
        raise ValueError("机器学习样本不足")
    rows = []
    labels = []
    for index in range(feature_lags, len(rets) - 1):
        rows.append(rets[index - feature_lags:index])
        labels.append(rets[index])
    train_x = np.asarray(rows[-lookback:], dtype=float)
    train_y = np.asarray(labels[-lookback:], dtype=float)
    design = np.column_stack([np.ones(len(train_x)), train_x])
    coef = _ridge_fit(design, train_y, ridge)
    latest = np.concatenate([[1.0], rets[-feature_lags:]])
    return float(latest @ coef)


def ml_statistical_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 12, feature_lags: int = 3,
    quantity: int = 100, ridge: float = 1e-6,
) -> tuple[BacktestOrder, ...]:
    """Walk-forward ridge forecast of next return from lagged returns only."""
    grouped = _group(bars)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        active = False
        closes = [bar.close for bar in history]
        start = lookback + feature_lags + 2
        for index in range(start, len(history)):
            forecast = ml_statistical_forecast(
                closes[:index + 1], lookback=lookback, feature_lags=feature_lags, ridge=ridge,
            )
            bar = history[index]
            if not active and forecast > 0:
                orders.append(_order(code, Side.BUY, bar.timestamp, "mlstat", quantity))
                active = True
            elif active and forecast <= 0:
                orders.append(_order(code, Side.SELL, bar.timestamp, "mlstat", quantity))
                active = False
    return tuple(orders)


def _shrink_covariance(returns: np.ndarray, shrinkage: float) -> np.ndarray:
    cov = np.cov(returns, rowvar=False, ddof=0)
    if cov.ndim == 0:
        cov = np.array([[float(cov)]])
    diag = np.diag(np.diag(cov))
    return (1.0 - shrinkage) * cov + shrinkage * diag


def _project_capped_simplex(weights: np.ndarray, max_weight: float, target: float) -> np.ndarray:
    w = np.clip(weights, 0.0, max_weight)
    for _ in range(len(w) + 3):
        total = float(w.sum())
        if abs(total - target) < 1e-12:
            break
        if total <= 0:
            w = np.full_like(w, min(max_weight, target / len(w)))
            break
        free = (w > 0) & (w < max_weight)
        if not np.any(free):
            break
        w[free] += (target - total) / float(np.sum(free))
        w = np.clip(w, 0.0, max_weight)
    total = float(w.sum())
    if total > 0 and abs(total - target) > 1e-8:
        w *= target / total
        w = np.clip(w, 0.0, max_weight)
    return w


def min_variance_weights(
    returns: np.ndarray, *, max_weight: float = 0.6, shrinkage: float = 0.2,
    target_exposure: float = 1.0,
) -> np.ndarray:
    if returns.ndim != 2 or returns.shape[1] < 2:
        raise ValueError("组合优化至少需要两只证券的收益矩阵")
    cov = _shrink_covariance(returns, shrinkage)
    n = cov.shape[0]
    weights = np.full(n, target_exposure / n)
    step = 0.25 / (float(np.linalg.norm(cov, ord=2)) + 1e-8)
    for _ in range(400):
        gradient = 2.0 * cov @ weights
        weights = _project_capped_simplex(weights - step * gradient, max_weight, target_exposure)
    return weights


def portfolio_optimization_weights(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, max_weight: float = 0.6,
    shrinkage: float = 0.2,
) -> dict[str, float]:
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    if len(stamps) <= lookback:
        raise ValueError("组合优化样本不足")
    codes = sorted(closes)
    matrix = np.column_stack([_returns(closes[code][-(lookback + 1):]) for code in codes])
    weights = min_variance_weights(matrix, max_weight=max_weight, shrinkage=shrinkage)
    return {code: float(weights[i]) for i, code in enumerate(codes)}


def _rebalance_orders(
    stamps, grouped, target_lots_by_index, family: str,
) -> tuple[BacktestOrder, ...]:
    orders: list[BacktestOrder] = []
    held = {code: 0 for code in grouped}
    for index, stamp in enumerate(stamps):
        target = target_lots_by_index[index]
        if target is None:
            continue
        for code in sorted(grouped):
            desired = int(target.get(code, 0))
            current = held[code]
            delta = desired - current
            if delta >= 100:
                qty = (delta // 100) * 100
                orders.append(_order(code, Side.BUY, stamp, family, qty))
                held[code] += qty
            elif delta <= -100:
                qty = ((-delta) // 100) * 100
                qty = min(qty, current)
                if qty >= 100:
                    orders.append(_order(code, Side.SELL, stamp, family, qty))
                    held[code] -= qty
    return tuple(orders)


def portfolio_optimization_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, max_weight: float = 0.6,
    capital: float = 100000.0, shrinkage: float = 0.2,
) -> tuple[BacktestOrder, ...]:
    """Rebalance to long-only minimum-variance weights; not a low-vol alias."""
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    codes = sorted(closes)
    targets: list[dict[str, int] | None] = []
    for index in range(len(stamps)):
        if index < lookback:
            targets.append(None)
            continue
        matrix = np.column_stack([
            _returns(closes[code][index - lookback:index + 1]) for code in codes
        ])
        weights = min_variance_weights(matrix, max_weight=max_weight, shrinkage=shrinkage)
        lots = {
            code: _lots_from_weight(float(weights[i]), float(closes[code][index]), capital)
            for i, code in enumerate(codes)
        }
        targets.append(lots)
    return _rebalance_orders(stamps, grouped, targets, "minvar")


def dynamic_allocation_weights(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, target_exposure: float = 0.9,
    max_weight: float = 0.6,
) -> dict[str, float]:
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    if len(stamps) <= lookback:
        raise ValueError("动态配置样本不足")
    eligible = []
    vols = {}
    for code, series in closes.items():
        momentum = float(series[-1] / series[-lookback - 1] - 1.0)
        rets = _returns(series[-(lookback + 1):])
        vols[code] = float(np.sqrt(np.mean(rets ** 2)))
        if momentum > 0:
            eligible.append(code)
    weights = {code: 0.0 for code in closes}
    if not eligible:
        return weights
    inv = {code: 1.0 / max(vols[code], 1e-8) for code in eligible}
    total = sum(inv.values())
    raw = {code: target_exposure * inv[code] / total for code in eligible}
    capped = {code: min(raw[code], max_weight) for code in eligible}
    scale = min(1.0, target_exposure / max(sum(capped.values()), 1e-12))
    for code, weight in capped.items():
        weights[code] = weight * scale
    return weights


def dynamic_allocation_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 20, capital: float = 100000.0,
    target_exposure: float = 0.9, max_weight: float = 0.6,
) -> tuple[BacktestOrder, ...]:
    """Allocate inverse-volatility risk across names with positive momentum."""
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    targets: list[dict[str, int] | None] = []
    for index in range(len(stamps)):
        if index < lookback:
            targets.append(None)
            continue
        window = [
            bar for code in grouped for bar in grouped[code] if bar.timestamp <= stamps[index]
        ]
        weights = dynamic_allocation_weights(
            window, lookback=lookback, target_exposure=target_exposure, max_weight=max_weight,
        )
        targets.append({
            code: _lots_from_weight(weights[code], float(closes[code][index]), capital)
            for code in grouped
        })
    return _rebalance_orders(stamps, grouped, targets, "dynalloc")


def classify_regime(
    bars: Iterable[HistoricalBar], *, lookback: int = 10, vol_threshold: float = 0.02,
) -> str:
    grouped = _group(bars)
    stamps, closes = _aligned_closes(grouped)
    if len(stamps) <= lookback:
        raise ValueError("市场状态样本不足")
    market = np.mean(np.vstack([closes[code] for code in closes]), axis=0)
    rets = _returns(market[-(lookback + 1):])
    vol = float(np.sqrt(np.mean(rets ** 2)))
    total = float(market[-1] / market[-lookback - 1] - 1.0)
    if vol >= vol_threshold and total < 0:
        return "risk_off"
    if vol >= vol_threshold:
        return "high_vol"
    if total > 0:
        return "risk_on"
    return "neutral"


def regime_detection_orders(
    bars: Iterable[HistoricalBar], *, lookback: int = 10, vol_threshold: float = 0.02,
    quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Trade the universe from an explicit volatility/return regime, not SMA."""
    grouped = _group(bars)
    stamps, _closes = _aligned_closes(grouped)
    orders: list[BacktestOrder] = []
    invested = False
    for index in range(lookback, len(stamps)):
        window = [
            bar for code in grouped for bar in grouped[code] if bar.timestamp <= stamps[index]
        ]
        regime = classify_regime(window, lookback=lookback, vol_threshold=vol_threshold)
        stamp = stamps[index]
        want = regime == "risk_on"
        if want and not invested:
            for code in sorted(grouped):
                orders.append(_order(code, Side.BUY, stamp, "regime", quantity))
            invested = True
        elif not want and invested:
            for code in sorted(grouped):
                orders.append(_order(code, Side.SELL, stamp, "regime", quantity))
            invested = False
    return tuple(orders)


def ensemble_orders(
    bars: Iterable[HistoricalBar], *, min_votes: int = 2, quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Enter only when at least min_votes independent members agree."""
    bars = tuple(bars)
    members = (
        sma_crossover_orders(bars, quantity=quantity),
        time_series_momentum_orders(bars, quantity=quantity),
        mean_reversion_orders(bars, quantity=quantity),
        close_breakout_orders(bars, quantity=quantity),
    )
    votes: dict[tuple, dict[str, int]] = defaultdict(lambda: {"buy": 0, "sell": 0})
    stamps = {}
    for member in members:
        for order in member:
            key = (order.signal_at, order.code)
            votes[key][order.side.value] += 1
            stamps[key] = order.signal_at
    grouped = _group(bars)
    orders: list[BacktestOrder] = []
    held = {code: False for code in grouped}
    for stamp, code in sorted(votes, key=lambda item: (item[0], item[1])):
        tally = votes[(stamp, code)]
        if not held[code] and tally["buy"] >= min_votes:
            orders.append(_order(code, Side.BUY, stamp, "ensemble", quantity))
            held[code] = True
        elif held[code] and tally["sell"] >= min_votes:
            orders.append(_order(code, Side.SELL, stamp, "ensemble", quantity))
            held[code] = False
    return tuple(orders)


def momentum_orders(bars: Iterable[HistoricalBar], **parameters) -> tuple[BacktestOrder, ...]:
    return time_series_momentum_orders(bars, **parameters)


def trend_orders(bars: Iterable[HistoricalBar], **parameters) -> tuple[BacktestOrder, ...]:
    return sma_crossover_orders(bars, **parameters)


def mean_reversion_family_orders(bars: Iterable[HistoricalBar], **parameters) -> tuple[BacktestOrder, ...]:
    return mean_reversion_orders(bars, **parameters)


def machine_learning_orders(
    bars: Iterable[HistoricalBar], *, method: str = "time_series_forecast", quantity: int = 100,
    lookback: int = 12, feature_lags: int = 3, ridge: float = 1e-6,
) -> tuple[BacktestOrder, ...]:
    from .algorithm_library import ml_forecast
    grouped = _group(bars)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        active = False
        closes = [bar.close for bar in history]
        start = lookback + feature_lags + 2
        for index in range(start, len(history)):
            window = closes[:index + 1]
            forecast = (
                ml_statistical_forecast(window, lookback=lookback, feature_lags=feature_lags, ridge=ridge)
                if method == "time_series_forecast" else ml_forecast(method, window)
            )
            bar = history[index]
            if not active and forecast > 0:
                orders.append(_order(code, Side.BUY, bar.timestamp, "ml", quantity))
                active = True
            elif active and forecast <= 0:
                orders.append(_order(code, Side.SELL, bar.timestamp, "ml", quantity))
                active = False
    return tuple(orders)


def trend_momentum_orders(
    bars: Iterable[HistoricalBar], *, method: str = "multi_timeframe", quantity: int = 100,
    fast: int = 5, slow: int = 20,
) -> tuple[BacktestOrder, ...]:
    from .algorithm_library import cross_sectional_momentum, multi_timeframe_signal
    grouped = _group(bars)
    if method == "trend_following":
        return sma_crossover_orders(bars, fast_window=fast, slow_window=slow, quantity=quantity)
    if method == "breakout":
        return close_breakout_orders(bars, quantity=quantity)
    stamps, closes = _aligned_closes(grouped)
    orders: list[BacktestOrder] = []
    if method == "cross_sectional_momentum":
        held: str | None = None
        for index in range(slow, len(stamps)):
            scores = cross_sectional_momentum(
                {code: closes[code][:index + 1] for code in closes}, lookback=slow,
            )
            winner = max(scores, key=lambda code: (scores[code], code))
            stamp = stamps[index]
            if held != winner:
                if held is not None:
                    orders.append(_order(held, Side.SELL, stamp, "xsmom", quantity))
                orders.append(_order(winner, Side.BUY, stamp, "xsmom", quantity))
                held = winner
        return tuple(orders)
    if method != "multi_timeframe":
        raise ValueError(f"未知趋势动量方法{method}")
    for code, history in sorted(grouped.items()):
        active = False
        series = [bar.close for bar in history]
        for index in range(slow, len(history)):
            signal = multi_timeframe_signal(series[:index + 1], fast=fast, slow=slow)
            bar = history[index]
            if not active and signal > 0:
                orders.append(_order(code, Side.BUY, bar.timestamp, "mtf", quantity))
                active = True
            elif active and signal <= 0:
                orders.append(_order(code, Side.SELL, bar.timestamp, "mtf", quantity))
                active = False
    return tuple(orders)


def volatility_family_orders(
    bars: Iterable[HistoricalBar], *, method: str = "targeting", quantity: int = 100,
    target_vol: float = 0.015, lookback: int = 20, implied_vol: Mapping[str, float] | None = None,
) -> tuple[BacktestOrder, ...]:
    from .algorithm_library import volatility_target_exposure, volatility_timing_exposure
    if method == "risk_premium":
        return volatility_risk_premium_orders(bars, lookback=lookback, implied_vol=implied_vol)
    grouped = _group(bars)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        active = False
        closes = [bar.close for bar in history]
        for index in range(lookback, len(history)):
            window = closes[:index + 1]
            if method == "forecasting":
                exposure = 1.0
            elif method == "timing":
                exposure = volatility_timing_exposure(window, target_vol=target_vol)
            elif method == "targeting":
                exposure = volatility_target_exposure(window, target_vol=target_vol)
            else:
                raise ValueError(f"未知波动率方法{method}")
            bar = history[index]
            want = exposure >= 0.5
            if want and not active:
                orders.append(_order(code, Side.BUY, bar.timestamp, "vol", quantity))
                active = True
            elif not want and active:
                orders.append(_order(code, Side.SELL, bar.timestamp, "vol", quantity))
                active = False
    return tuple(orders)


def market_microstructure_orders(
    bars: Iterable[HistoricalBar], *, method: str = "order_flow", **_payload,
) -> tuple[BacktestOrder, ...]:
    _group(bars)
    raise ValueError(
        f"市场微观结构方法{method}缺少盘口/逐笔/竞价证据合同，禁止用日线收盘价冒充微观结构信号"
    )


def adaptive_reinforcement_orders(
    bars: Iterable[HistoricalBar], *, method: str = "regime_detection", quantity: int = 100,
    lookback: int = 10, vol_threshold: float = 0.02,
) -> tuple[BacktestOrder, ...]:
    from .algorithm_library import tabular_q_policy
    if method == "regime_detection":
        return regime_detection_orders(
            bars, lookback=lookback, vol_threshold=vol_threshold, quantity=quantity,
        )
    if method == "dynamic_allocation":
        return dynamic_allocation_orders(bars, lookback=max(lookback, 20))
    if method == "strategy_selection":
        return regime_detection_orders(
            bars, lookback=lookback, vol_threshold=vol_threshold, quantity=quantity,
        )
    if method != "reinforcement_learning":
        raise ValueError(f"未知自适应方法{method}")
    grouped = _group(bars)
    orders: list[BacktestOrder] = []
    for code, history in sorted(grouped.items()):
        closes = [bar.close for bar in history]
        policy = tabular_q_policy(closes)
        active = False
        rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
        for index in range(6, len(history)):
            state = 1 if sum(rets[index - 6:index - 1]) / 5 > 0 else 0
            action = policy[(state, 1 if active else 0)]
            bar = history[index]
            if not active and action == 1:
                orders.append(_order(code, Side.BUY, bar.timestamp, "qlearn", quantity))
                active = True
            elif active and action == 2:
                orders.append(_order(code, Side.SELL, bar.timestamp, "qlearn", quantity))
                active = False
    return tuple(orders)


FAMILY_GENERATORS = {
    "momentum": momentum_orders,
    "trend": trend_orders,
    "mean_reversion": mean_reversion_family_orders,
    "statistical_arbitrage": statistical_arbitrage_orders,
    "multi_factor": multi_factor_orders,
    "market_neutral": market_neutral_orders,
    "volatility_risk_premium": volatility_risk_premium_orders,
    "ml_statistical": ml_statistical_orders,
    "portfolio_optimization": portfolio_optimization_orders,
    "dynamic_allocation": dynamic_allocation_orders,
    "regime_detection": regime_detection_orders,
    "ensemble": ensemble_orders,
    "machine_learning": machine_learning_orders,
    "trend_momentum": trend_momentum_orders,
    "volatility": volatility_family_orders,
    "market_microstructure": market_microstructure_orders,
    "adaptive_reinforcement": adaptive_reinforcement_orders,
}


def generate_family_orders(
    family: str, bars: Iterable[HistoricalBar], parameters: Mapping | None = None,
) -> tuple[BacktestOrder, ...]:
    canonical = canonicalize_family(family)
    generator = FAMILY_GENERATORS[canonical]
    params = dict(FAMILY_DEFAULT_PARAMETERS[canonical])
    if parameters:
        params.update({key: value for key, value in parameters.items() if key != "family"})
    accepted = signature(generator).parameters
    kwargs = {key: value for key, value in params.items() if key in accepted}
    return generator(bars, **kwargs)

"""Leakage-aware walk-forward validation for precomputed strategy return series.

Research only: this module evaluates supplied returns; it does not generate
signals, fit models, select parameters, or authorize production deployment.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite, sqrt
from numbers import Real
from statistics import mean, pstdev
from typing import Sequence


def _finite_real(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值") from None
    if not isfinite(number):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值")
    return number


@dataclass(frozen=True)
class ValidationWindow:
    train_start: int
    train_end: int
    validation_start: int
    validation_end: int
    test_start: int
    test_end: int


@dataclass(frozen=True)
class ReturnMetrics:
    observations: int
    total_return: float
    max_drawdown: float
    sharpe: float | None
    positive_period_rate: float


@dataclass(frozen=True)
class CostStressResult:
    cost_bps: float
    validation: ReturnMetrics
    test: ReturnMetrics
    validation_passed: bool
    test_passed: bool


@dataclass(frozen=True)
class FoldResult:
    window: ValidationWindow
    train: ReturnMetrics
    validation: ReturnMetrics
    test: ReturnMetrics
    cost_stress: tuple[CostStressResult, ...]
    overfit_gap: float
    status: str


def make_windows(n: int, train_size: int, validation_size: int, test_size: int,
                 step: int | None = None, embargo: int = 0) -> tuple[ValidationWindow, ...]:
    """Create expanding chronological folds with embargo between partitions."""
    if any(isinstance(x, bool) or not isinstance(x, int) for x in (n, train_size, validation_size, test_size, embargo)):
        raise ValueError("窗口参数必须为整数")
    if min(n, train_size, validation_size, test_size) <= 0 or embargo < 0:
        raise ValueError("样本长度和窗口必须为正数，embargo不能为负")
    step = test_size if step is None else step
    if isinstance(step, bool) or not isinstance(step, int) or step <= 0:
        raise ValueError("step必须为正整数")
    out: list[ValidationWindow] = []
    train_end = train_size
    while True:
        val_start = train_end + embargo
        val_end = val_start + validation_size
        test_start = val_end + embargo
        test_end = test_start + test_size
        if test_end > n:
            break
        out.append(ValidationWindow(0, train_end, val_start, val_end, test_start, test_end))
        train_end += step
    if not out:
        raise ValueError("样本不足以形成至少一个含隔离区的训练/验证/测试窗口")
    return tuple(out)


def _metrics(values: Sequence[float]) -> ReturnMetrics:
    if not values:
        raise ValueError("收益序列不能为空")
    normalized = [_finite_real(value, "每期收益") for value in values]
    if any(value <= -1 for value in normalized):
        raise ValueError("每期收益必须大于-100%")
    equity = peak = 1.0
    max_dd = 0.0
    for r in normalized:
        equity *= 1.0 + r
        if not isfinite(equity):
            raise ValueError("复利权益计算溢出，拒绝生成无效回测指标")
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak if peak else 0.0)
    try:
        volatility = pstdev(normalized)
        sharpe = mean(normalized) / volatility * sqrt(252) if volatility > 0 else None
    except (OverflowError, ValueError, ZeroDivisionError):
        raise ValueError("回测收益统计发生数值溢出，拒绝生成结果") from None
    if not isfinite(max_dd) or (sharpe is not None and not isfinite(sharpe)):
        raise ValueError("回测统计指标溢出或非有限，拒绝生成结果")
    return ReturnMetrics(len(values), equity - 1.0, max_dd, sharpe,
                         sum(x > 0 for x in values) / len(values))


def evaluate_walk_forward(timestamps: Sequence[datetime], gross_returns: Sequence[float],
                          turnover: Sequence[float], train_size: int,
                          validation_size: int, test_size: int,
                          cost_scenarios_bps: Sequence[float] = (0.0, 5.0, 10.0),
                          step: int | None = None, embargo: int = 0,
                          max_test_drawdown: float = 0.20) -> tuple[FoldResult, ...]:
    """Evaluate chronological folds and transaction-cost sensitivity.

    turnover is non-negative one-way notional turnover per period (e.g. 0.5).
    Returns are decimal returns (e.g. 0.01 = 1%). Cost is deducted per period.
    """
    n = len(timestamps)
    if n != len(gross_returns) or n != len(turnover):
        raise ValueError("时间、收益和换手序列长度必须一致")
    if n == 0:
        raise ValueError("输入序列不能为空")
    if any(not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None for t in timestamps):
        raise ValueError("所有时间戳必须为带时区datetime")
    if any(timestamps[i] >= timestamps[i + 1] for i in range(n - 1)):
        raise ValueError("时间戳必须严格递增且不得重复")
    turnover_values = tuple(_finite_real(x, "换手率") for x in turnover)
    if any(x < 0 for x in turnover_values):
        raise ValueError("换手率必须为有限非负数值")
    gross_values = tuple(_finite_real(x, "毛收益") for x in gross_returns)
    if any(x <= -1 for x in gross_values):
        raise ValueError("毛收益必须为有限数值且大于-100%")
    turnover = turnover_values
    gross_returns = gross_values
    max_test_drawdown = _finite_real(max_test_drawdown, "最大测试回撤阈值")
    if not 0 <= max_test_drawdown <= 1:
        raise ValueError("最大测试回撤阈值必须为0到1之间的有限数值")
    try:
        costs = tuple(cost_scenarios_bps)
    except TypeError as exc:
        raise ValueError("成本情景必须是数值序列") from exc
    costs = tuple(_finite_real(x, "成本情景") for x in costs)
    if not costs or any(x < 0 or x >= 10000 for x in costs):
        raise ValueError("成本情景必须是非空的有限非负基点数值列表")
    windows = make_windows(n, train_size, validation_size, test_size, step, embargo)
    results: list[FoldResult] = []
    for w in windows:
        base_cost = costs[0]
        def net_slice(start: int, end: int, bps: float) -> list[float]:
            return [gross_returns[i] - turnover[i] * bps / 10000 for i in range(start, end)]
        # Compare train and OOS periods on the same base-cost basis.
        train = _metrics(net_slice(w.train_start, w.train_end, base_cost))
        validation = _metrics(net_slice(w.validation_start, w.validation_end, base_cost))
        test = _metrics(net_slice(w.test_start, w.test_end, base_cost))
        stress: list[CostStressResult] = []
        for bps in costs:
            vm = _metrics(net_slice(w.validation_start, w.validation_end, bps))
            tm = _metrics(net_slice(w.test_start, w.test_end, bps))
            validation_passed = (
                vm.total_return > 0 and vm.max_drawdown <= max_test_drawdown
            )
            test_passed = tm.total_return > 0 and tm.max_drawdown <= max_test_drawdown
            stress.append(CostStressResult(
                bps, vm, tm, validation_passed, test_passed
            ))
        gap = train.total_return - test.total_return
        passed = all(x.validation_passed and x.test_passed for x in stress)
        status = "research_pass_pending_independent_review" if passed else "research_failed_cost_or_risk_stress"
        results.append(FoldResult(w, train, validation, test, tuple(stress), gap, status))
    return tuple(results)

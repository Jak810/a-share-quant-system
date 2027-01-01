"""Reproducible backtest manifests and layered return reporting.

Theoretical, simulated-execution and executable-market results are stored as
separate series. A matching manifest hash is required before two runs can be
treated as the same experiment. This module does not claim live performance.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Mapping, Sequence

from .walk_forward import evaluate_walk_forward
from .risk_regime import assess_market_risk


RETURN_LAYERS = ("theoretical", "simulated_execution", "executable_market")


@dataclass(frozen=True)
class BacktestManifest:
    dataset_sha256: str
    code_sha256: str
    parameter_sha256: str
    execution_assumptions_sha256: str
    manifest_sha256: str


@dataclass(frozen=True)
class LayeredBacktestResult:
    manifest: BacktestManifest
    theoretical_return: float
    simulated_execution_return: float
    executable_market_return: float | None
    walk_forward_folds: int
    regime_label: str
    notes: tuple[str, ...]


def _digest(payload: Mapping) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False).encode()).hexdigest()


def build_backtest_manifest(
    *, dataset_sha256: str, code_sha256: str, parameters: Mapping,
    execution_assumptions: Mapping,
) -> BacktestManifest:
    for name, value in (("dataset_sha256", dataset_sha256), ("code_sha256", code_sha256)):
        if not isinstance(value, str) or len(value) != 64:
            raise ValueError(f"{name}必须为SHA-256")
    parameter_sha256 = _digest(dict(parameters))
    execution_assumptions_sha256 = _digest(dict(execution_assumptions))
    manifest_sha256 = _digest({
        "dataset_sha256": dataset_sha256,
        "code_sha256": code_sha256,
        "parameter_sha256": parameter_sha256,
        "execution_assumptions_sha256": execution_assumptions_sha256,
    })
    return BacktestManifest(
        dataset_sha256, code_sha256, parameter_sha256,
        execution_assumptions_sha256, manifest_sha256,
    )


def layered_returns(
    *,
    theoretical: Sequence[float],
    simulated_execution: Sequence[float],
    executable_market: Sequence[float] | None,
) -> dict[str, float | None]:
    if not theoretical or len(theoretical) != len(simulated_execution):
        raise ValueError("理论收益与模拟执行收益必须等长且非空")
    if executable_market is not None and len(executable_market) != len(theoretical):
        raise ValueError("可执行市场收益长度必须与其他层一致")
    def _compound(values: Sequence[float]) -> float:
        equity = 1.0
        for value in values:
            equity *= 1.0 + float(value)
        return equity - 1.0
    return {
        "theoretical": _compound(theoretical),
        "simulated_execution": _compound(simulated_execution),
        "executable_market": None if executable_market is None else _compound(executable_market),
    }


def evaluate_research_backtest(
    *,
    manifest: BacktestManifest,
    timestamps,
    theoretical_returns: Sequence[float],
    simulated_returns: Sequence[float],
    turnover: Sequence[float],
    train_size: int,
    validation_size: int,
    test_size: int,
    benchmark_label: str,
    volatility20: float,
    executable_returns: Sequence[float] | None = None,
) -> LayeredBacktestResult:
    layers = layered_returns(
        theoretical=theoretical_returns,
        simulated_execution=simulated_returns,
        executable_market=executable_returns,
    )
    folds = evaluate_walk_forward(
        timestamps, simulated_returns, turnover,
        train_size, validation_size, test_size,
    )
    regime = assess_market_risk(benchmark_label, volatility20)
    notes = [
        "理论收益忽略成交约束；模拟执行收益计入回测成交假设。",
        "可执行市场表现需要真实成交或授权行情，缺失时保持为空。",
        "合成或本地夹具结果不得写成真实市场验收。",
    ]
    return LayeredBacktestResult(
        manifest, float(layers["theoretical"]), float(layers["simulated_execution"]),
        None if layers["executable_market"] is None else float(layers["executable_market"]),
        len(folds), regime.label, tuple(notes),
    )

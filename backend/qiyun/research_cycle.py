"""Governed research cycle: discover, convert, backtest, rank, human admission.

Automatic discovery and ranking never grant trading permission. Admission is a
research-state change only and still cannot create orders or broker authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import Callable, Sequence

from .backtest import EventBacktester, FeeSchedule, HistoricalBar
from .research_governance import RankedCandidate, ResearchAdmissionLedger, ResearchCandidate, rank_candidates
from .signals import sma_crossover_orders


TRADING_PERMISSION_GRANTED = False


@dataclass(frozen=True)
class ConvertedStrategy:
    strategy_id: str
    family: str
    source_uri: str
    artifact_sha256: str
    parameters: dict
    trading_permission: bool = False


@dataclass(frozen=True)
class ResearchCycleResult:
    converted: ConvertedStrategy
    backtest_trade_count: int
    ranking: tuple[RankedCandidate, ...]
    admitted: bool
    trading_permission: bool
    notes: tuple[str, ...]


def convert_discovery_to_strategy(*, discovery_id: str, family: str, source_uri: str,
                                  license_id: str) -> ConvertedStrategy:
    if license_id not in {"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0"}:
        raise PermissionError("许可不允许把发现结果转换为可实验策略实现")
    if family not in {"momentum", "mean_reversion", "factor", "trend"}:
        family = "trend"
    params = {"fast_window": 5, "slow_window": 20, "family": family}
    digest = sha256(json.dumps({
        "discovery_id": discovery_id, "source_uri": source_uri,
        "license_id": license_id, "parameters": params,
    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return ConvertedStrategy(discovery_id, family, source_uri, digest, params, False)


def run_converted_backtest(strategy: ConvertedStrategy, bars: Sequence[HistoricalBar],
                           fees: FeeSchedule) -> int:
    if strategy.trading_permission:
        raise PermissionError("研究转换结果不得携带交易权限")
    orders = sma_crossover_orders(
        bars, fast_window=int(strategy.parameters["fast_window"]),
        slow_window=int(strategy.parameters["slow_window"]),
    )
    report = EventBacktester(100000, fees).run(bars, orders)
    return report.trade_count


def run_research_cycle(
    *,
    discovery_id: str,
    family: str,
    source_uri: str,
    license_id: str,
    bars: Sequence[HistoricalBar],
    fees: FeeSchedule,
    candidate: ResearchCandidate,
    family_candidates: Sequence[ResearchCandidate],
    family_attestation,
    family_verifier: Callable[..., bool],
    now: datetime,
    admission_ledger: ResearchAdmissionLedger | None = None,
    approvals=None,
    dataset_provenance_verifier=None,
    allowed_dataset_providers=None,
) -> ResearchCycleResult:
    converted = convert_discovery_to_strategy(
        discovery_id=discovery_id, family=family, source_uri=source_uri, license_id=license_id,
    )
    trades = run_converted_backtest(converted, bars, fees)
    ranking = rank_candidates(
        family_candidates, family_attestation=family_attestation,
        family_verifier=family_verifier, now=now,
        dataset_provenance_verifier=dataset_provenance_verifier,
        allowed_dataset_providers=allowed_dataset_providers,
    )
    admitted = False
    notes = [
        "研究排名使用多重检验校正，但不授予交易权限。",
        "候选准入必须经过双人人工审批；本周期默认不自动准入。",
    ]
    if admission_ledger is not None:
        if not approvals:
            notes.append("缺少人工审批，候选保持未准入。")
        else:
            ranked = next(item for item in ranking if item.candidate_id == candidate.candidate_id)
            admission_ledger.admit(
                candidate, approvals, now=now, ranking=ranked,
                family_candidates=family_candidates,
                family_attestation=family_attestation,
                family_verifier=family_verifier,
                dataset_provenance_verifier=dataset_provenance_verifier,
                allowed_dataset_providers=allowed_dataset_providers,
            )
            admitted = True
            notes.append("人工审批已记录为研究准入，仍无交易权限。")
    return ResearchCycleResult(converted, trades, ranking, admitted, TRADING_PERMISSION_GRANTED, tuple(notes))

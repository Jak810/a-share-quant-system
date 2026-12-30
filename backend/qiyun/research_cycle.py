"""Governed research cycle: discover, convert, backtest, rank, PAPER admission.

Objective versioned criteria may admit a strategy to PAPER trading. Live
permission, live capital and live risk-budget increases still require explicit
human authorization and cannot be granted by this cycle.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import Callable, Sequence

from .backtest import EventBacktester, FeeSchedule, HistoricalBar
from .paper_admission import PaperAdmissionCriteria, PaperAdmissionRegistry, evaluate_paper_admission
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
    paper_trading: bool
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
    paper_registry: PaperAdmissionRegistry | None = None,
    paper_criteria: PaperAdmissionCriteria | None = None,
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
    paper_trading = False
    notes = [
        "研究实验和参数调整可自动进行，无需逐项人工审批。",
        "达到版本化客观标准的策略可自动进入PAPER模拟交易。",
        "实盘权限、实盘资金和实盘风险预算提升必须人工授权，且不可绕过。",
    ]
    ranked = next(item for item in ranking if item.candidate_id == candidate.candidate_id)
    if paper_registry is not None and paper_criteria is not None:
        passed, blockers = evaluate_paper_admission(candidate, ranked, paper_criteria)
        if passed:
            paper_registry.admit_paper(candidate, ranked, paper_criteria, now=now)
            paper_trading = True
            admitted = True
            notes.append("已按版本化标准自动进入PAPER，仍无实盘权限。")
        else:
            notes.append("未达到PAPER准入标准:" + ",".join(blockers))
    if admission_ledger is not None and approvals:
        admission_ledger.admit(
            candidate, approvals, now=now, ranking=ranked,
            family_candidates=family_candidates,
            family_attestation=family_attestation,
            family_verifier=family_verifier,
            dataset_provenance_verifier=dataset_provenance_verifier,
            allowed_dataset_providers=allowed_dataset_providers,
        )
        admitted = True
        notes.append("人工研究审批已记录；该记录本身仍不授予实盘权限。")
    return ResearchCycleResult(
        converted, trades, ranking, admitted, paper_trading,
        TRADING_PERMISSION_GRANTED, tuple(notes),
    )

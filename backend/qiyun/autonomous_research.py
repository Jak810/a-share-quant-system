"""Autonomous research orchestration over existing discovery, signals and registries.

Research and simulation may run without per-experiment human approval. Failed
fingerprints are remembered and not repeated without new evidence. Live trading
permission is never issued here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Mapping, Sequence

from .backtest import EventBacktester, FeeSchedule, HistoricalBar
from .backtest_gates import evaluate_backtest_credibility
from .paper_admission import LIVE_PERMISSION, PaperAdmissionCriteria, evaluate_paper_admission
from .performance_analytics import evaluate_extended_performance, rank_strategies
from .strategy_families import (
    FAMILY_DEFAULT_PARAMETERS, FAMILY_IMPLEMENTATION_STATUS, canonicalize_family,
    generate_family_orders,
)
from .unified_risk_runtime import UnifiedRiskRuntime
from .walk_forward import make_windows


STRATEGY_FAMILIES = tuple(FAMILY_IMPLEMENTATION_STATUS)

IMPLEMENTED_BASELINES = {
    name: name for name, status in FAMILY_IMPLEMENTATION_STATUS.items()
    if status != "blocked"
}


@dataclass(frozen=True)
class ResearchExperimentRecord:
    fingerprint: str
    family: str
    status: str
    net_return: float | None
    reason: str


class FailedExperimentMemory:
    def __init__(self, database: str | Path):
        raw = str(database)
        if raw == ":memory:" or raw.startswith("file:"):
            raise ValueError("失败实验记忆必须持久化")
        self.database = str(Path(database).expanduser().resolve())
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS research_memory(
                fingerprint TEXT PRIMARY KEY, family TEXT NOT NULL,
                status TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
                reason TEXT NOT NULL, recorded_at TEXT NOT NULL)""")

    def fingerprint(self, family: str, parameters: dict, dataset_sha256: str) -> str:
        payload = json.dumps({
            "family": family, "parameters": parameters, "dataset_sha256": dataset_sha256,
        }, sort_keys=True, separators=(",", ":"))
        return sha256(payload.encode()).hexdigest()

    def should_skip(self, fingerprint: str, evidence_sha256: str) -> bool:
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "SELECT status,evidence_sha256 FROM research_memory WHERE fingerprint=?",
                (fingerprint,),
            ).fetchone()
        return bool(row and row[0] == "FAILED" and row[1] == evidence_sha256)

    def record(self, fingerprint: str, family: str, status: str,
               evidence_sha256: str, reason: str, recorded_at: datetime) -> None:
        if recorded_at.tzinfo is None:
            raise ValueError("记录时间必须带时区")
        with sqlite3.connect(self.database) as db:
            db.execute(
                """INSERT OR REPLACE INTO research_memory(
                    fingerprint,family,status,evidence_sha256,reason,recorded_at)
                   VALUES(?,?,?,?,?,?)""",
                (fingerprint, family, status, evidence_sha256, reason,
                 recorded_at.astimezone(timezone.utc).isoformat()),
            )


def run_family_baseline(
    family: str, bars: Sequence[HistoricalBar], fees: FeeSchedule,
    parameters: Mapping | None = None,
) -> float:
    canonical = canonicalize_family(family)
    if FAMILY_IMPLEMENTATION_STATUS[canonical] == "blocked":
        generate_family_orders(canonical, bars, parameters)
    orders = generate_family_orders(canonical, bars, parameters or FAMILY_DEFAULT_PARAMETERS[canonical])
    report = EventBacktester(100000, fees).run(bars, orders)
    return report.net_return


HYPOTHESIS_FAMILIES = (
    "trend_momentum", "multi_factor", "statistical_arbitrage", "machine_learning",
    "volatility", "portfolio_optimization", "adaptive_reinforcement", "mean_reversion",
)


@dataclass(frozen=True)
class ResearchHypothesis:
    hypothesis_id: str
    family: str
    parameters: dict
    rationale: str


@dataclass(frozen=True)
class AutonomousResearchResult:
    hypotheses: tuple[ResearchHypothesis, ...]
    ranked_ids: tuple[str, ...]
    rejected: tuple[str, ...]
    paper_candidates: tuple[str, ...]
    live_permission: bool
    notes: tuple[str, ...]


def generate_hypotheses(families: Sequence[str] | None = None) -> tuple[ResearchHypothesis, ...]:
    selected = tuple(families or HYPOTHESIS_FAMILIES)
    hypotheses = []
    for family in selected:
        canonical = canonicalize_family(family)
        if FAMILY_IMPLEMENTATION_STATUS[canonical] == "blocked":
            continue
        base = dict(FAMILY_DEFAULT_PARAMETERS[canonical])
        hypotheses.append(ResearchHypothesis(
            f"{canonical}-base", canonical, base, f"{canonical} default research hypothesis",
        ))
        if "lookback" in base:
            variant = dict(base)
            variant["lookback"] = int(base["lookback"]) + 5
            hypotheses.append(ResearchHypothesis(
                f"{canonical}-lookback", canonical, variant, f"{canonical} slower lookback variant",
            ))
    return tuple(hypotheses)


def _equity_from_returns(returns: Sequence[float], initial: float = 100.0) -> list[float]:
    equity = [initial]
    value = initial
    for item in returns:
        value *= 1.0 + item
        equity.append(value)
    return equity[1:]


def run_autonomous_research(
    bars: Sequence[HistoricalBar],
    fees: FeeSchedule,
    *,
    families: Sequence[str] | None = None,
    max_experiments: int = 16,
    paper_criteria: PaperAdmissionCriteria | None = None,
    risk_runtime: UnifiedRiskRuntime | None = None,
    synthetic_fixture: bool = True,
) -> AutonomousResearchResult:
    if LIVE_PERMISSION:
        raise RuntimeError("live permission constant corrupted")
    if max_experiments <= 0:
        raise ValueError("实验预算必须为正")
    hypotheses = generate_hypotheses(families)[:max_experiments]
    scored = []
    rejected = []
    notes = [
        "常规研究实验无需逐项人工审批。",
        "合成夹具结果不是真实数据验收，也不构成盈利证据。",
        "人工智能不得授予实盘权限或提高实盘风险限额。",
    ]
    if risk_runtime is not None:
        notes.append(
            f"候选仓位必须经过统一风险运行时 {risk_runtime.policy.policy_id}，不得绕过组合硬上限。"
        )
    credibility = evaluate_backtest_credibility(
        quality=None, signal_times=(), bar_times=(), universe_as_of=None,
        security_master=None, historical_attributes=None, includes_delisted=False,
        corporate_actions_point_in_time=False, execution_model="simplified_daily_open",
        auction_evidence_present=False, synthetic_fixture=synthetic_fixture,
    )
    notes.append("回测可信度:" + credibility.grade)
    for hypothesis in hypotheses:
        try:
            net = run_family_baseline(hypothesis.family, bars, fees, hypothesis.parameters)
        except ValueError as exc:
            rejected.append(hypothesis.hypothesis_id)
            notes.append(f"{hypothesis.hypothesis_id}失败:{exc}")
            continue
        report = EventBacktester(100000, fees).run(
            bars, generate_family_orders(hypothesis.family, bars, hypothesis.parameters),
        )
        equity = [value for _stamp, value in report.equity_curve]
        dates = [stamp for stamp, _value in report.equity_curve]
        if len(equity) < 12:
            rejected.append(hypothesis.hypothesis_id)
            continue
        returns = [equity[i] / equity[i - 1] - 1.0 for i in range(1, len(equity))]
        try:
            windows = make_windows(len(returns), train_size=4, validation_size=2, test_size=2, embargo=1)
        except ValueError:
            rejected.append(hypothesis.hypothesis_id)
            continue
        oos = []
        insample = []
        for window in windows:
            insample.extend(returns[window.train_start:window.train_end])
            oos.extend(returns[window.test_start:window.test_end])
        if not oos or not insample:
            rejected.append(hypothesis.hypothesis_id)
            continue
        is_mean = sum(insample) / len(insample)
        oos_mean = sum(oos) / len(oos)
        overfit = is_mean - oos_mean
        perf = evaluate_extended_performance(
            dates, equity, initial_equity=report.initial_cash,
            turnover=report.trade_count / max(len(equity), 1),
            total_costs=report.total_fees, total_slippage=report.total_slippage_cost,
            out_of_sample=True, regime="research",
        )
        if oos_mean <= 0 or overfit > 0.01 or (perf.sharpe is not None and perf.sharpe <= 0):
            rejected.append(hypothesis.hypothesis_id)
            continue
        scored.append((hypothesis, perf, net, oos_mean, overfit))
    ranked = []
    if scored:
        ranks = rank_strategies([item[1] for item in scored])
        order = sorted(range(len(scored)), key=lambda i: ranks[i])
        ranked = [scored[i][0].hypothesis_id for i in order]
    paper = []
    if paper_criteria is not None:
        notes.append("PAPER准入仍取决于版本化客观标准，且永不授予实盘权限。")
    _ = evaluate_paper_admission
    notes.append("新闻事件信号可与八族策略一并研究，但不得直接授权交易或开空。")
    return AutonomousResearchResult(
        hypotheses, tuple(ranked), tuple(rejected), tuple(paper), False, tuple(notes),
    )


def flag_deterioration(*, recent_sharpe: float, baseline_sharpe: float,
                       recent_drawdown: float, max_drawdown: float) -> tuple[str, ...]:
    flags = []
    if recent_sharpe < baseline_sharpe * 0.5:
        flags.append("SHARPE_DETERIORATION")
    if recent_drawdown > max_drawdown:
        flags.append("DRAWDOWN_INVALIDATION")
    if recent_sharpe <= 0:
        flags.append("NON_POSITIVE_RECENT_SHARPE")
    return tuple(flags)

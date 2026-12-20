"""Fail-closed integration of research, validation, portfolio risk and pre-trade review.

This orchestrator consumes explicit upstream reports. It does not fetch data,
fit strategies, infer missing evidence, create orders, or contact a broker.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime
import hashlib
import json
from typing import Mapping, Sequence

from .allocation import AllocationCandidate, AllocationPlan, allocate_capital
from .models import Account, AuthorizationStage, RiskConfig
from .opportunity_scan import OpportunityScanReport
from .portfolio import CorrelationPair
from .portfolio_risk import PortfolioRiskReport, assess_portfolio_risk
from .pretrade_gate import (
    CheckStatus, EvidenceCheck, PreTradeReview, REQUIRED_CHECKS,
    build_pretrade_review,
)
from .risk_regime import RegimeAssessment
from .walk_forward import FoldResult


@dataclass(frozen=True)
class EntryReference:
    """Externally reviewed entry/stop references for a ranked research candidate."""
    entry_price: float
    stop_price: float


@dataclass(frozen=True)
class IntegratedCycle:
    status: str
    portfolio_risk: PortfolioRiskReport
    allocation: AllocationPlan
    review: PreTradeReview | None
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    order_created: bool = False
    broker_authorized: bool = False


def _digest(payload: object) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str,
                      separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _check(status: CheckStatus, payload: object, now: datetime, detail: str = "") -> EvidenceCheck:
    return EvidenceCheck(status, _digest(payload), now, detail)

def _valid_sha256(value: str) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        int(value, 16)
        return True
    except ValueError:
        return False


def run_integrated_review(
    *,
    opportunity_report: OpportunityScanReport,
    regime: RegimeAssessment,
    account: Account,
    entry_references: Mapping[str, EntryReference],
    sector_by_code: Mapping[str, str],
    correlations: Sequence[CorrelationPair],
    validation_folds: Sequence[FoldResult],
    data_quality_passed: bool,
    strategy_research_passed: bool,
    independent_validation_approved: bool,
    stage: AuthorizationStage,
    now: datetime,
    market_data_as_of: datetime,
    risk_config: RiskConfig | None = None,
    max_sector_exposure: float | None = None,
) -> IntegratedCycle:
    """Run the integrated research-to-human-review path, always fail closed.

    The three explicit approval booleans are attestations from upstream checks;
    this function hashes and records them but cannot independently verify their
    truth. A walk-forward fold's research-pass label is not treated as approval.
    """
    cfg = risk_config or RiskConfig()
    blockers: list[str] = []
    warnings: list[str] = []

    portfolio = assess_portfolio_risk(account, sector_by_code, correlations, cfg)
    if not portfolio.valid or not portfolio.allowed_for_research:
        blockers.extend(portfolio.blockers or ("组合风险未通过",))
    if not opportunity_report.coverage_passed or opportunity_report.decision_status != "RESEARCH_ONLY":
        blockers.append("机会扫描覆盖率或研究状态未通过")
    if not opportunity_report.opportunities:
        blockers.append("机会扫描没有可用候选")
    if regime.risk_multiplier <= 0:
        blockers.append("市场风险预算为零，禁止新增风险")
    if not regime.data_sufficient:
        warnings.append("市场宽度证据不足或已降级，不能声称完成全市场风险确认")
    if not data_quality_passed:
        blockers.append("行情数据质量未获明确通过")
    if not strategy_research_passed:
        blockers.append("策略研究未获明确通过")
    if not validation_folds:
        blockers.append("缺少Walk-forward验证折")
    elif any(f.status != "research_pass_pending_independent_review" for f in validation_folds):
        blockers.append("至少一个Walk-forward验证折未通过研究门槛")
    if not independent_validation_approved:
        blockers.append("独立样本外验证尚未获得明确审批")

    candidates: list[AllocationCandidate] = []
    for ranked in opportunity_report.opportunities:
        ref = entry_references.get(ranked.code)
        if ref is None:
            warnings.append(f"{ranked.code}缺少经复核的入场/止损参考，不进入资金分配")
            continue
        candidates.append(AllocationCandidate(
            ranked.code, ranked.score, ref.entry_price, ref.stop_price, ranked.industry
        ))

    allocation = allocate_capital(
        account, candidates, sector_by_code=sector_by_code,
        correlations=correlations, config=cfg,
        max_sector_exposure=max_sector_exposure,
    )
    if not allocation.valid:
        blockers.extend(allocation.warnings or ("资金分配输入无效",))
    if not allocation.lines:
        blockers.append("没有候选通过资金分配约束")

    # Evidence is generated from actual supplied upstream objects, never placeholders.
    checks = {
        "market_data": _check(CheckStatus.PASS if opportunity_report.source and _valid_sha256(opportunity_report.batch_sha256) else CheckStatus.UNKNOWN,
                               {"source": opportunity_report.source, "batch_sha256": opportunity_report.batch_sha256,
                                "session_date": opportunity_report.as_of}, market_data_as_of),
        "data_quality": _check(CheckStatus.PASS if data_quality_passed else CheckStatus.FAIL,
                                {"passed": data_quality_passed, "batch_sha256": opportunity_report.batch_sha256}, now),
        "market_regime": _check(CheckStatus.PASS if regime.risk_multiplier > 0 else CheckStatus.FAIL,
                                 asdict(regime), now),
        "strategy_research": _check(CheckStatus.PASS if strategy_research_passed else CheckStatus.FAIL,
                                     {"passed": strategy_research_passed,
                                      "opportunities": [asdict(x) for x in opportunity_report.opportunities]}, now),
        "out_of_sample_validation": _check(
            CheckStatus.PASS if validation_folds and all(f.status == "research_pass_pending_independent_review" for f in validation_folds)
            and independent_validation_approved else CheckStatus.FAIL,
            {"folds": [asdict(x) for x in validation_folds],
             "independent_approved": independent_validation_approved}, now),
        "portfolio_risk": _check(CheckStatus.PASS if portfolio.valid and portfolio.allowed_for_research else CheckStatus.FAIL,
                                  asdict(portfolio), now),
        "capital_allocation": _check(CheckStatus.PASS if allocation.valid and allocation.lines else CheckStatus.FAIL,
                                      asdict(allocation), now),
    }

    if blockers:
        # Still produce an auditable blocked review when a valid allocation line exists;
        # otherwise use a deliberately incomplete intent which the gate will reject.
        warnings.append("集成流程只生成审查资料，不签发授权、不创建订单")
    chosen = allocation.lines[0] if allocation.lines else None
    intent = ({"code": chosen.code, "side": "buy", "shares": chosen.shares,
               "limit_price": chosen.entry_price, "reason": "集成研究流程生成的待人工复核候选"}
              if chosen else {"code": "", "side": "buy", "shares": 0,
                              "limit_price": 0, "reason": "无可分配候选"})
    review = build_pretrade_review(order_intent=intent, checks=checks,
                                   stage=stage, now=now)
    all_blockers = tuple(dict.fromkeys(blockers + list(review.blockers)))
    status = "READY_FOR_HUMAN_REVIEW" if not all_blockers and review.status == "READY_FOR_HUMAN_REVIEW" else "BLOCKED"
    if status == "BLOCKED" and review.status != "BLOCKED":
        review = replace(review, status="BLOCKED", blockers=all_blockers)
    return IntegratedCycle(status, portfolio, allocation, review, all_blockers,
                           tuple(warnings + list(portfolio.warnings) + list(allocation.warnings)),
                           False, False)

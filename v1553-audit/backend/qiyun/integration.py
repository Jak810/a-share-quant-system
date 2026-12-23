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
from .risk_policy import RiskPolicySnapshot
from .opportunity_scan import OpportunityScanReport
from .portfolio import CorrelationPair
from .portfolio_risk import PortfolioRiskReport, assess_portfolio_risk
from .pretrade_gate import (
    CheckStatus, EvidenceCheck, PreTradeReview, REQUIRED_CHECKS,
    build_pretrade_review,
)
from .risk_regime import RegimeAssessment
from .walk_forward import FoldResult
from .central_risk_service import CentralRiskResult, CentralRiskService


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
    risk_policy_id: str | None = None
    risk_policy_version: str | None = None
    risk_policy_sha256: str | None = None
    stage: AuthorizationStage | None = None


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
    risk_policy: RiskPolicySnapshot | None = None,
    max_sector_exposure: float | None = None,
    central_risk_service: CentralRiskService | None = None,
    central_risk_result: CentralRiskResult | None = None,
    account_id: str | None = None,
) -> IntegratedCycle:
    """Run the integrated research-to-human-review path, always fail closed.

    The three explicit approval booleans are attestations from upstream checks;
    this function hashes and records them but cannot independently verify their
    truth. A walk-forward fold's research-pass label is not treated as approval.
    """
    if risk_config is not None and risk_policy is not None:
        raise ValueError("不得同时传入risk_config与risk_policy")
    if risk_policy is not None and not isinstance(risk_policy, RiskPolicySnapshot):
        raise ValueError("中央风险政策快照类型无效")
    if stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE} and risk_policy is None:
        policy_blocker = "交易审查流程缺少中央风险政策快照，拒绝使用分散默认参数"
    elif stage == AuthorizationStage.MANUAL_LIVE and not risk_policy.fully_approved:
        policy_blocker = "MANUAL_LIVE缺少完整批准且已生效的中央风险政策快照"
    else:
        policy_blocker = None
    cfg = risk_policy.config if risk_policy is not None else (risk_config or RiskConfig())
    blockers: list[str] = []
    if policy_blocker:
        blockers.append(policy_blocker)
    central_risk_verified = False
    exposure_ledgers_verified = False
    # PAPER does not reserve budget before human approval. The controlled-order
    # coordinator performs the authoritative risk revaluation, exposure checks,
    # budget reservation and order creation atomically after approval. Defer
    # only these two checks to that transaction; never defer them for live stages.
    paper_risk_deferred = (
        stage == AuthorizationStage.PAPER
        and central_risk_service is None and central_risk_result is None
    )
    if stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}:
        if paper_risk_deferred:
            pass
        elif central_risk_service is None or central_risk_result is None or not account_id or risk_policy is None:
            blockers.append("集成交易入口缺少中央风险服务的有效预算预留及穿透风险快照，旧入口已封闭")
        else:
            central_risk_verified = central_risk_service.verify_result(
                central_risk_result, account_id=account_id, policy=risk_policy)
            exposure = central_risk_result.exposure if isinstance(central_risk_result, CentralRiskResult) else None
            exposure_ledgers_verified = bool(
                exposure is not None
                and exposure.valid
                and exposure.market_value is not None
                and exposure.concentration is not None
                and exposure.concentration.complete
            )
            if not central_risk_verified:
                blockers.append("中央风险预算预留、账户或政策身份核验失败")
            if not exposure_ledgers_verified:
                blockers.append("市场价值敞口账或集中度风险账不完整")
    trusted_central_result = central_risk_result if isinstance(central_risk_result, CentralRiskResult) else None
    warnings: list[str] = []
    if paper_risk_deferred:
        warnings.append("PAPER中央风险重估、穿透敞口与预算预留延后至人工审批后的订单准入事务内强制复核")

    portfolio = assess_portfolio_risk(account, sector_by_code, correlations, policy=risk_policy) if risk_policy is not None else assess_portfolio_risk(account, sector_by_code, correlations, cfg)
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
        correlations=correlations,
        policy=risk_policy if risk_policy is not None else None,
        config=cfg if risk_policy is None else None,
        max_sector_exposure=max_sector_exposure,
    )
    if not allocation.valid:
        blockers.extend(allocation.warnings or ("资金分配输入无效",))
    if not allocation.lines:
        blockers.append("没有候选通过资金分配约束")

    # Evidence is generated from actual supplied upstream objects, never placeholders.
    policy_evidence = ({"policy_id": risk_policy.policy_id,
                        "version": risk_policy.version,
                        "sha256": risk_policy.content_sha256,
                        "status": risk_policy.status}
                       if risk_policy is not None else {"legacy_config": risk_config is not None,
                                                       "policy": "not_injected"})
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
        "risk_policy": _check(
            CheckStatus.PASS if risk_policy is not None and
            (stage != AuthorizationStage.MANUAL_LIVE or risk_policy.fully_approved)
            else CheckStatus.FAIL if stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}
            else CheckStatus.UNKNOWN,
            policy_evidence, now),
        "central_risk_budget": _check(
            CheckStatus.DEFERRED if paper_risk_deferred else CheckStatus.PASS if central_risk_verified else CheckStatus.FAIL
            if stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE} else CheckStatus.UNKNOWN,
            {"verified": central_risk_verified,
             "reservation_id": (trusted_central_result.reservation.reservation_id
                                if trusted_central_result and trusted_central_result.reservation else None)}, now),
        "exposure_ledgers": _check(
            CheckStatus.DEFERRED if paper_risk_deferred else CheckStatus.PASS if exposure_ledgers_verified else CheckStatus.FAIL
            if stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE} else CheckStatus.UNKNOWN,
            {"verified": exposure_ledgers_verified,
             "source_digest": (trusted_central_result.exposure.market_value.source_digest
                               if trusted_central_result and trusted_central_result.exposure
                               and trusted_central_result.exposure.market_value else None)}, now),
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
                           False, False,
                           risk_policy.policy_id if risk_policy else None,
                           risk_policy.version if risk_policy else None,
                           risk_policy.content_sha256 if risk_policy else None,
                           stage)

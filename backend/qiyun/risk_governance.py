"""Production-oriented risk governance for research and paper operation.

Hard limits, strategy budgets and dual approval are enforced here. A completed
approval can change a paper or research control. It cannot enable live trading.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from .accounting_event_contract import DualApprovalEvidence, verify_dual_approval
from .unified_risk_runtime import HARD_RISK_PER_TRADE, HARD_SINGLE_NAME, HARD_TOTAL_EXPOSURE


LIVE_PERMISSION = False


@dataclass(frozen=True)
class RiskBudget:
    account_risk: float
    single_name: float
    total_exposure: float
    strategy_limits: dict[str, float]

    def __post_init__(self) -> None:
        if self.account_risk > HARD_RISK_PER_TRADE or self.account_risk <= 0:
            raise ValueError("账户单笔风险不得超过硬上限2%")
        if self.single_name > HARD_SINGLE_NAME or self.single_name <= 0:
            raise ValueError("单票暴露不得超过硬上限25%")
        if self.total_exposure > HARD_TOTAL_EXPOSURE or self.total_exposure <= 0:
            raise ValueError("总暴露不得超过硬上限50%")
        if any(limit <= 0 or limit > self.total_exposure for limit in self.strategy_limits.values()):
            raise ValueError("策略限额必须为正且不超过总暴露上限")


@dataclass(frozen=True)
class GovernanceDecision:
    allowed: bool
    reason: str
    live_permission: bool = False


class RiskGovernance:
    def __init__(self, budget: RiskBudget, authorized_approvers: frozenset[str]):
        if len(authorized_approvers) < 2:
            raise ValueError("双重审批至少需要两名授权审批人")
        self.budget = budget
        self.authorized_approvers = authorized_approvers
        self.exceptions: list[str] = []
        self.halted = False

    def check_order(self, *, strategy_id: str, name_weight: float, total_exposure: float,
                    trade_risk: float) -> GovernanceDecision:
        if self.halted:
            return GovernanceDecision(False, "风险治理处于异常停机，拒绝新风险")
        if trade_risk > self.budget.account_risk:
            return GovernanceDecision(False, "超过账户单笔风险预算")
        if name_weight > self.budget.single_name:
            return GovernanceDecision(False, "超过单票暴露上限")
        if total_exposure > self.budget.total_exposure:
            return GovernanceDecision(False, "超过总暴露上限")
        limit = self.budget.strategy_limits.get(strategy_id)
        if limit is None:
            return GovernanceDecision(False, "策略未配置独立风险限额")
        if name_weight > limit:
            return GovernanceDecision(False, "超过策略限额")
        return GovernanceDecision(True, "风险预算检查通过")

    def request_change(self, change: str) -> str:
        if "live" in change.lower() or "实盘" in change:
            raise PermissionError("风险治理变更不能申请实盘权限")
        return sha256(change.encode("utf-8")).hexdigest()

    def approve_change(
        self, *, request_sha256: str, initiator_id: str,
        approvals: tuple[DualApprovalEvidence, ...], now: datetime, verifier,
    ) -> GovernanceDecision:
        if any(item.approver_id not in self.authorized_approvers for item in approvals):
            return GovernanceDecision(False, "审批人不在授权名单")
        if not verify_dual_approval(
            request_sha256=request_sha256, initiator_id=initiator_id,
            approvals=approvals, now=now, verifier=verifier,
        ):
            return GovernanceDecision(False, "双重审批未通过")
        return GovernanceDecision(True, "双重审批通过，仍不授予实盘权限")

    def record_exception(self, reason: str) -> None:
        if not reason.strip():
            raise ValueError("异常原因不能为空")
        self.exceptions.append(reason)
        self.halted = True

    def recover(self, *, request_sha256: str, initiator_id: str,
                approvals: tuple[DualApprovalEvidence, ...], now: datetime, verifier) -> GovernanceDecision:
        decision = self.approve_change(
            request_sha256=request_sha256, initiator_id=initiator_id,
            approvals=approvals, now=now, verifier=verifier,
        )
        if decision.allowed:
            self.halted = False
            self.exceptions.append("recovered")
        return decision

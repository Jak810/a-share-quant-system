"""Mobile control plane for PAPER monitoring and dual approval.

Approvals follow the same dual-approval rule as risk governance. A phone
approval cannot enable live trading or submit a real order.
"""
from __future__ import annotations

from datetime import datetime

from .accounting_event_contract import DualApprovalEvidence
from .risk_governance import RiskGovernance
from .security_controls import HashChainAudit, IdentityDirectory, authorize


class MobileControlService:
    def __init__(self, directory: IdentityDirectory, governance: RiskGovernance, audit: HashChainAudit):
        self.directory = directory
        self.governance = governance
        self.audit = audit
        self.live_permission = False

    def overview(self, principal_id: str, snapshot: dict) -> dict:
        authorize(self.directory, principal_id, "monitor")
        return {
            "mode": "PAPER",
            "live_permission": False,
            "cash": snapshot.get("cash"),
            "positions": snapshot.get("positions", {}),
            "orders": snapshot.get("orders", []),
            "alerts": snapshot.get("alerts", []),
            "reports": snapshot.get("reports", []),
        }

    def submit_approval(
        self, *, principal_id: str, request_sha256: str, initiator_id: str,
        approvals: tuple[DualApprovalEvidence, ...], now: datetime, verifier,
    ) -> dict:
        authorize(self.directory, principal_id, "approve")
        decision = self.governance.approve_change(
            request_sha256=request_sha256, initiator_id=initiator_id,
            approvals=approvals, now=now, verifier=verifier,
        )
        self.audit.append(
            at=now, actor=principal_id, action="mobile_approval",
            payload={"request": request_sha256, "allowed": decision.allowed, "live": False},
        )
        return {
            "allowed": decision.allowed,
            "reason": decision.reason,
            "live_permission": False,
        }

    def enable_live(self, principal_id: str) -> None:
        authorize(self.directory, principal_id, "approve")
        raise PermissionError("手机审批不能开启实盘交易")

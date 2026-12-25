"""Controlled facade joining policy identity, exposure validation and loss-risk reservations.

This is a single-process/service-boundary reference. It does not create orders or broker permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping, Sequence
import sqlite3

from .models import AuthorizationStage
from .risk_budget import Reservation, RiskBudgetLedger
from .risk_exposure import Component, ETFComponentSnapshot, ExposureSnapshot, Holding, build_exposure_snapshot
from .risk_policy import RiskPolicySnapshot


@dataclass(frozen=True)
class CentralRiskResult:
    allowed: bool
    exposure: ExposureSnapshot
    reservation: Reservation | None
    blockers: tuple[str, ...]


class CentralRiskService:
    def __init__(self, budget_ledger: RiskBudgetLedger):
        if not isinstance(budget_ledger, RiskBudgetLedger):
            raise ValueError("必须注入中央风险预算账本")
        self._budget = budget_ledger
        # The lock table is shared with ReconciliationEngine. Create it here too,
        # so risk reservation is fail-closed even before the first report arrives.
        db = sqlite3.connect(self._budget.database)
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS reconciliation_locks(
                account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")
            db.commit()
        finally:
            db.close()

    def _account_locked(self, account_id: str) -> bool:
        try:
            db = sqlite3.connect(self._budget.database)
            try:
                row = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (account_id,)).fetchone()
                return bool(row and row[0])
            finally:
                db.close()
        except sqlite3.Error:
            return True

    def verify_result(self, result: object, *, account_id: str, policy: RiskPolicySnapshot) -> bool:
        """Fail closed: this legacy result envelope has no independent evidence binding.

        A caller can construct ``CentralRiskResult`` and ``ExposureSnapshot`` values
        directly. Reloading only the reservation does not authenticate the exposure
        book, prove freshness, or bind the snapshot to the reservation transaction.
        Until a coordinator-issued, immutable and independently verifiable risk
        authorization contract replaces this legacy envelope, it must never satisfy
        a decision or integration gate.
        """
        return False

    def assess_and_reserve(
        self, *, account_id: str, asset_type: str, strategy_id: str,
        risk_amount: object, idempotency_key: str, policy: RiskPolicySnapshot,
        holdings: Sequence[Holding], etf_components: Mapping[str, ETFComponentSnapshot],
        security_metadata: Mapping[str, Component], as_of: date,
        stage: AuthorizationStage,
    ) -> CentralRiskResult:
        raise PermissionError(
            "旧CentralRiskService预算预留入口已封闭；必须使用可信快照驱动的RiskControlledOrderCoordinator"
        )

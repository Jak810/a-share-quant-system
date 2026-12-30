"""Single risk-calculation runtime for research, backtest, paper and future live.

Approved or paper-frozen policy files are mandatory. Code defaults must never
silently replace a versioned policy. Live stages remain fail-closed without
authenticated approval. Hard caps cannot be widened by regime multipliers.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .models import AuthorizationStage, RiskConfig
from .risk_policy import RiskPolicySnapshot, load_runtime_policy
from .risk_regime import RegimeAssessment, assess_market_risk
from .sizing import size_long_quantity
from .backtest import FeeSchedule, FeeScheduleBook


HARD_RISK_PER_TRADE = 0.02
HARD_SINGLE_NAME = 0.25
HARD_TOTAL_EXPOSURE = 0.50


@dataclass(frozen=True)
class UnifiedRiskDecision:
    shares: int
    policy_id: str
    policy_version: str
    policy_sha256: str
    regime_multiplier: float
    hard_limits_applied: bool
    live_permission: bool


class UnifiedRiskRuntime:
    def __init__(self, policy_path: str | Path, *, stage: AuthorizationStage,
                 approval_verifier=None):
        if stage == AuthorizationStage.GUARDED_AUTO:
            raise PermissionError("GUARDED_AUTO未开放")
        self.policy_path = Path(policy_path)
        self.stage = stage
        self.approval_verifier = approval_verifier
        self.policy: RiskPolicySnapshot = load_runtime_policy(
            policy_path, stage=stage, approval_verifier=approval_verifier,
        )
        self._assert_hard_limits(self.policy.config)

    def clone(self) -> "UnifiedRiskRuntime":
        """Return an independently initialized runtime with the same policy inputs."""
        return UnifiedRiskRuntime(
            self.policy_path, stage=self.stage, approval_verifier=self.approval_verifier,
        )

    @staticmethod
    def _assert_hard_limits(config: RiskConfig) -> None:
        if (config.risk_per_trade > HARD_RISK_PER_TRADE
                or config.max_single_name > HARD_SINGLE_NAME
                or config.max_total_exposure > HARD_TOTAL_EXPOSURE):
            raise PermissionError("风险政策试图放宽不可突破的账户硬上限")

    def size_research_or_paper(
        self, *, cash: float, equity: float, price: float, stop_distance_pct: float,
        fees: FeeSchedule | FeeScheduleBook, benchmark_label: str, volatility20: float,
        fee_date=None,
    ) -> UnifiedRiskDecision:
        if self.stage == AuthorizationStage.MANUAL_LIVE and not self.policy.live_approved:
            raise PermissionError("实盘风险计算需要已验证的人工批准政策")
        regime: RegimeAssessment = assess_market_risk(benchmark_label, volatility20)
        multiplier = min(1.0, max(0.0, regime.risk_multiplier))
        adjusted = RiskConfig(
            risk_per_trade=min(HARD_RISK_PER_TRADE, self.policy.config.risk_per_trade * multiplier),
            max_single_name=min(HARD_SINGLE_NAME, self.policy.config.max_single_name),
            max_total_exposure=min(HARD_TOTAL_EXPOSURE, self.policy.config.max_total_exposure * multiplier
                                   if multiplier < 1 else self.policy.config.max_total_exposure),
            max_stop_distance=self.policy.config.max_stop_distance,
            max_daily_loss=self.policy.config.max_daily_loss,
            max_drawdown=self.policy.config.max_drawdown,
            lot_size=self.policy.config.lot_size,
        )
        shares = size_long_quantity(
            cash=cash, equity=equity, price=price, stop_distance_pct=stop_distance_pct,
            fees=fees, risk_config=adjusted, fee_date=fee_date,
        )
        return UnifiedRiskDecision(
            shares, self.policy.policy_id, self.policy.version, self.policy.content_sha256,
            multiplier, True, False,
        )

    def recover_risk_budget(self, *, current_drawdown: float, recovered: bool) -> float:
        if current_drawdown >= self.policy.config.max_drawdown and not recovered:
            return 0.0
        if recovered and current_drawdown < self.policy.config.max_drawdown:
            return self.policy.config.risk_per_trade
        return self.policy.config.risk_per_trade

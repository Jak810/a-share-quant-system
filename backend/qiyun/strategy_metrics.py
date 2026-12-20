"""Strategy scorecards and guarded research-only weight proposals."""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class StrategyScorecard:
    strategy_id: str
    trades: int
    wins: int
    gross_profit: float
    gross_loss: float  # absolute value
    net_pnl: float
    max_drawdown: float

    def __post_init__(self) -> None:
        if not self.strategy_id.strip():
            raise ValueError("strategy_id不能为空")
        if self.trades < 0 or not 0 <= self.wins <= self.trades:
            raise ValueError("交易数或盈利次数无效")
        if min(self.gross_profit, self.gross_loss, self.max_drawdown) < 0:
            raise ValueError("利润、亏损绝对值和回撤不得为负")
        if not all(isfinite(x) for x in (self.gross_profit, self.gross_loss, self.net_pnl, self.max_drawdown)):
            raise ValueError("指标必须是有限数值")

    @property
    def win_rate(self) -> float | None:
        return self.wins / self.trades if self.trades else None

    @property
    def profit_factor(self) -> float | None:
        if self.gross_loss == 0:
            return None if self.gross_profit == 0 else float("inf")
        return self.gross_profit / self.gross_loss


@dataclass(frozen=True)
class WeightProposal:
    strategy_id: str
    current_weight: float
    proposed_weight: float
    reason: str
    status: str = "research_only_pending_validation_and_human_approval"


def propose_weight(scorecard: StrategyScorecard, current_weight: float,
                   min_trades: int = 30, max_step: float = 0.05) -> WeightProposal:
    """Suggest a bounded research weight change; never mutates production config."""
    if not 0 <= current_weight <= 1 or not 0 < max_step <= 0.25:
        raise ValueError("权重或调整步长无效")
    if scorecard.trades < min_trades:
        return WeightProposal(scorecard.strategy_id, current_weight, current_weight,
                              f"样本不足：{scorecard.trades}/{min_trades}，不调整")
    # Conservative heuristic: only propose a small increase when PF > 1.2,
    # win-rate >= 50%, and drawdown <= 10%; otherwise trim modestly.
    pf = scorecard.profit_factor
    if pf is not None and pf > 1.2 and (scorecard.win_rate or 0) >= 0.5 and scorecard.max_drawdown <= 0.10:
        new = min(1.0, current_weight + max_step)
        reason = "历史样本指标达到研究阈值，建议小幅上调；仍需样本外验证与人工审批"
    elif scorecard.net_pnl < 0 or scorecard.max_drawdown > 0.15:
        new = max(0.0, current_weight - max_step)
        reason = "净收益为负或回撤偏高，建议研究性下调；不得自动修改生产权重"
    else:
        new = current_weight
        reason = "证据不足以支持权重变化，保持不变"
    return WeightProposal(scorecard.strategy_id, current_weight, new, reason)

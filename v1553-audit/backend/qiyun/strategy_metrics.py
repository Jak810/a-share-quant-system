"""Strategy scorecards and guarded research-only weight proposals."""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
from numbers import Real


def _finite_number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name}必须为有限数值且不得为布尔值")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name}必须为有限数值且不得为布尔值") from None
    if not isfinite(number):
        raise ValueError(f"{name}必须为有限数值且不得为布尔值")
    return number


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
        if (not isinstance(self.strategy_id, str) or not self.strategy_id.strip()
                or self.strategy_id != self.strategy_id.strip() or len(self.strategy_id) > 128
                or any(ord(char) < 32 or ord(char) == 127 for char in self.strategy_id)):
            raise ValueError("strategy_id必须为规范的非空字符串")
        if (isinstance(self.trades, bool) or not isinstance(self.trades, int)
                or isinstance(self.wins, bool) or not isinstance(self.wins, int)
                or self.trades < 0 or not 0 <= self.wins <= self.trades):
            raise ValueError("交易数或盈利次数无效")
        gross_profit = _finite_number(self.gross_profit, "gross_profit")
        gross_loss = _finite_number(self.gross_loss, "gross_loss")
        _finite_number(self.net_pnl, "net_pnl")
        max_drawdown = _finite_number(self.max_drawdown, "max_drawdown")
        if min(gross_profit, gross_loss) < 0 or not 0 <= max_drawdown <= 1:
            raise ValueError("利润和亏损绝对值不得为负，回撤必须在0到1之间")

    @property
    def win_rate(self) -> float | None:
        return self.wins / self.trades if self.trades else None

    @property
    def profit_factor(self) -> float | None:
        # A zero-loss sample has no finite denominator and is not evidence
        # for an unbounded profit factor or an automatic research weight increase.
        if self.gross_loss == 0:
            return None
        ratio = self.gross_profit / self.gross_loss
        return ratio if isfinite(ratio) else None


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
    if not isinstance(scorecard, StrategyScorecard):
        raise TypeError("scorecard必须为StrategyScorecard")
    current = _finite_number(current_weight, "current_weight")
    step = _finite_number(max_step, "max_step")
    if not 0 <= current <= 1 or not 0 < step <= 0.25:
        raise ValueError("权重或调整步长无效")
    if isinstance(min_trades, bool) or not isinstance(min_trades, int) or min_trades < 1:
        raise ValueError("min_trades必须为正整数")
    current_weight, max_step = current, step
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

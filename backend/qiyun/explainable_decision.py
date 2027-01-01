"""Explainable research decision pipeline.

Every decision records inputs, signal contributions, risk checks and a reason.
The pipeline can form research or paper candidates. It never grants live
permission and never opens a short.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import Mapping


LIVE_PERMISSION = False


@dataclass(frozen=True)
class SignalContribution:
    source: str
    score: float
    reason: str

    def __post_init__(self) -> None:
        if self.source not in {"market", "strategy", "news", "portfolio", "risk"}:
            raise ValueError("决策贡献来源无效")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("决策贡献必须说明原因")


@dataclass(frozen=True)
class ExplainableDecision:
    decision_id: str
    code: str
    action: str
    inputs: Mapping[str, object]
    contributions: tuple[SignalContribution, ...]
    risk_checks: tuple[str, ...]
    reason: str
    live_permission: bool
    transcript_sha256: str

    def __post_init__(self) -> None:
        if self.live_permission:
            raise PermissionError("决策记录不得授予实盘权限")
        if self.action not in {"HOLD", "RESEARCH_BUY", "RESEARCH_REDUCE", "REJECTED"}:
            raise ValueError("决策动作无效")


def _digest(payload: Mapping) -> str:
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def decide(
    *,
    code: str,
    as_of: datetime,
    market_regime: str,
    strategy_score: float,
    news_score: float | None,
    position_shares: int,
    sellable_shares: int,
    risk_allowed: bool,
    risk_reason: str,
    requested_live: bool = False,
) -> ExplainableDecision:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("决策时点必须带时区")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("证券代码无效")
    if market_regime not in {"risk_on", "neutral", "risk_off"}:
        raise ValueError("市场状态无效")
    if position_shares < 0 or sellable_shares < 0 or sellable_shares > position_shares:
        raise ValueError("持仓或可卖数量无效，系统只做多")
    if requested_live:
        raise PermissionError("决策流水线不能授予实盘权限")

    contributions = [
        SignalContribution("market", {"risk_on": 1.0, "neutral": 0.0, "risk_off": -1.0}[market_regime],
                           f"市场状态={market_regime}"),
        SignalContribution("strategy", float(strategy_score), f"策略得分={strategy_score:.4f}"),
        SignalContribution("portfolio", float(position_shares), f"当前多头={position_shares},可卖={sellable_shares}"),
        SignalContribution("risk", 1.0 if risk_allowed else -1.0, risk_reason),
    ]
    if news_score is None:
        contributions.append(SignalContribution("news", 0.0, "新闻输入缺失，不把缺失当作中性利好"))
    else:
        contributions.append(SignalContribution("news", float(news_score), f"新闻得分={news_score:.4f}"))

    risk_checks = (
        "LONG_ONLY",
        "NO_LIVE_PERMISSION",
        "RISK_ALLOWED" if risk_allowed else "RISK_BLOCKED",
        "T_PLUS_ONE_SELLABLE",
    )
    inputs = {
        "code": code,
        "as_of": as_of.isoformat(),
        "market_regime": market_regime,
        "strategy_score": strategy_score,
        "news_score": news_score,
        "position_shares": position_shares,
        "sellable_shares": sellable_shares,
        "risk_allowed": risk_allowed,
        "risk_reason": risk_reason,
    }

    if not risk_allowed:
        action, reason = "REJECTED", "风险检查未通过:" + risk_reason
    elif market_regime == "risk_off" and position_shares == 0:
        action, reason = "HOLD", "风险规避状态下不新开多头"
    elif news_score is not None and news_score < 0 and position_shares > 0:
        if sellable_shares <= 0:
            action, reason = "HOLD", "负向新闻但T+1可卖数量为0，不能减仓也不能开空"
        else:
            action, reason = "RESEARCH_REDUCE", "负向新闻仅允许减持可卖多头，不能开空"
    elif strategy_score > 0 and market_regime != "risk_off" and (news_score is None or news_score >= 0):
        action, reason = "RESEARCH_BUY", "策略与市场状态支持研究性买入候选，仍需独立风险与人工审查"
    else:
        action, reason = "HOLD", "综合信号未形成买入或减持"

    payload = {
        "inputs": inputs,
        "contributions": [item.__dict__ for item in contributions],
        "risk_checks": risk_checks,
        "action": action,
        "reason": reason,
        "live_permission": False,
    }
    digest = _digest(payload)
    return ExplainableDecision(
        digest[:16], code, action, inputs, tuple(contributions), risk_checks,
        reason, False, digest,
    )

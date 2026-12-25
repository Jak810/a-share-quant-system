"""Deterministic research roles and opportunity arbitration.

These are rule-based review agents, not autonomous LLM agents. They only assess
caller-supplied, provenance-tagged evidence and never create broker orders.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Sequence


@dataclass(frozen=True)
class FactorEvidence:
    factor: str
    value: float
    weight: float
    source: str
    observed_at: datetime
    batch_id: str
    rationale: str

    def __post_init__(self) -> None:
        for name in ("factor", "source", "batch_id", "rationale"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("因子证据必须包含规范名称、来源、批次ID和理由")
        if (not isinstance(self.observed_at, datetime)
                or self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None):
            raise ValueError("因子时间戳必须为带有效时区的datetime")
        if (isinstance(self.value, bool) or not isinstance(self.value, (int, float))
                or not isfinite(self.value) or not -1 <= self.value <= 1):
            raise ValueError("因子值必须是-1到1之间的有限数")
        if (isinstance(self.weight, bool) or not isinstance(self.weight, (int, float))
                or not isfinite(self.weight) or not 0 <= self.weight <= 1):
            raise ValueError("因子权重必须在0到1之间")


@dataclass(frozen=True)
class CandidateInput:
    code: str
    as_of: datetime
    evidence: tuple[FactorEvidence, ...]
    invalidation: str
    data_quality: str = "valid"
    market_regime: str = "neutral"
    already_held: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("标的代码必须为规范非空字符串")
        if (not isinstance(self.as_of, datetime)
                or self.as_of.tzinfo is None or self.as_of.utcoffset() is None):
            raise ValueError("评估时间必须为带有效时区的datetime")
        if not isinstance(self.evidence, tuple) or any(
                not isinstance(item, FactorEvidence) for item in self.evidence):
            raise ValueError("evidence必须为FactorEvidence不可变元组")
        if not isinstance(self.invalidation, str) or not self.invalidation.strip():
            raise ValueError("必须提供信号失效条件")
        if not isinstance(self.data_quality, str) or self.data_quality not in {"valid", "degraded", "rejected", "unknown"}:
            raise ValueError("未知的数据质量状态")
        if not isinstance(self.market_regime, str) or self.market_regime not in {"risk_on", "neutral", "risk_off", "unknown"}:
            raise ValueError("未知的市场状态")
        if type(self.already_held) is not bool:
            raise ValueError("already_held必须为bool")


@dataclass(frozen=True)
class AgentOpinion:
    role: str
    verdict: str  # support / caution / veto
    score: float
    reasons: tuple[str, ...]
    evidence_refs: tuple[str, ...]


@dataclass(frozen=True)
class ResearchDecision:
    code: str
    score: float
    status: str  # research_candidate / observe / veto
    opinions: tuple[AgentOpinion, ...]
    evidence_refs: tuple[str, ...]
    invalidation: str
    executable: bool = False


def analyst_review(candidate: CandidateInput) -> AgentOpinion:
    """Weighted factor aggregation; values must already be normalized upstream."""
    if not candidate.evidence:
        return AgentOpinion("analyst", "caution", 0.0, ("没有可审计因子证据",), ())
    weight_sum = sum(x.weight for x in candidate.evidence)
    if weight_sum <= 0:
        return AgentOpinion("analyst", "caution", 0.0, ("有效因子权重为零",), ())
    raw = sum(x.value * x.weight for x in candidate.evidence) / weight_sum
    score = round((raw + 1) * 50, 2)
    verdict = "support" if score >= 65 else "caution"
    return AgentOpinion("analyst", verdict, score,
                        (f"基于{len(candidate.evidence)}项带来源因子计算，归一化评分{score:.2f}",),
                        tuple(dict.fromkeys(x.batch_id for x in candidate.evidence)))


def skeptic_review(candidate: CandidateInput, now: datetime, max_age_seconds: int = 86400) -> AgentOpinion:
    reasons: list[str] = []
    if not candidate.evidence:
        reasons.append("缺少证据，无法复核")
    if not candidate.invalidation.strip():
        reasons.append("缺少信号失效条件")
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool) or max_age_seconds <= 0:
        reasons.append("因子最大有效期必须为正整数秒")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        reasons.append("审查时间缺少时区")
    else:
        if candidate.as_of > now:
            reasons.append("候选评估时间晚于审查时间，拒绝未来时点证据")
        for item in candidate.evidence:
            if item.observed_at > candidate.as_of:
                reasons.append(f"因子{item.factor}晚于候选评估时点，构成前视偏差")
                continue
            age = (now - item.observed_at).total_seconds()
            if age < 0 or age > max_age_seconds:
                reasons.append(f"因子{item.factor}时间异常或过期")
    if candidate.data_quality != "valid":
        reasons.append(f"数据质量为{candidate.data_quality}，不能视为可靠证据")
    verdict = "veto" if reasons else "support"
    return AgentOpinion("skeptic", verdict, 0.0,
                        tuple(reasons) if reasons else ("证据来源、批次、时间和失效条件通过规则复核",),
                        tuple(dict.fromkeys(x.batch_id for x in candidate.evidence)))


def risk_review(candidate: CandidateInput) -> AgentOpinion:
    reasons: list[str] = []
    if candidate.market_regime in {"risk_off", "unknown"}:
        reasons.append(f"市场状态{candidate.market_regime}，否决新增风险")
    if candidate.already_held:
        reasons.append("该标的已有持仓，按既定规则禁止重复叠加买点仓位")
    if candidate.data_quality != "valid":
        reasons.append("数据质量未达到有效状态")
    verdict = "veto" if reasons else "support"
    return AgentOpinion("risk", verdict, 0.0,
                        tuple(reasons) if reasons else ("基础市场与持仓约束未触发否决",),
                        tuple(dict.fromkeys(x.batch_id for x in candidate.evidence)))


def review_candidate(candidate: CandidateInput, now: datetime,
                     min_score: float = 65.0) -> ResearchDecision:
    """Independent analyst/skeptic/risk review; risk veto always dominates."""
    if (isinstance(min_score, bool) or not isinstance(min_score, (int, float))
            or not isfinite(min_score) or not 0 <= min_score <= 100):
        raise ValueError("min_score必须为0到100之间的有限数值")
    opinions = (analyst_review(candidate), skeptic_review(candidate, now), risk_review(candidate))
    refs = tuple(dict.fromkeys(ref for op in opinions for ref in op.evidence_refs))
    score = opinions[0].score
    if any(op.verdict == "veto" for op in opinions):
        status = "veto"
    elif opinions[0].verdict != "support" or score < min_score:
        status = "observe"
    else:
        status = "research_candidate"
    return ResearchDecision(candidate.code, score, status, opinions, refs,
                            candidate.invalidation, executable=False)


def scan_opportunities(candidates: Sequence[CandidateInput], now: datetime,
                       min_score: float = 65.0) -> tuple[ResearchDecision, ...]:
    """Rank caller-provided candidates. Does not fetch or fabricate market data."""
    decisions = [review_candidate(c, now, min_score) for c in candidates]
    rank = {"research_candidate": 0, "observe": 1, "veto": 2}
    return tuple(sorted(decisions, key=lambda d: (rank[d.status], -d.score, d.code)))

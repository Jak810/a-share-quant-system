"""Deterministic, role-separated research review panel.

These are auditable rule agents, not LLM agents or independent evidence sources.
They review signed-off dossier fields and can only recommend research status.
"""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
from numbers import Real
from types import MappingProxyType
from typing import Mapping, Sequence


def _finite_real(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值") from None
    if not isfinite(number):
        raise ValueError(f"{name}必须为有限实数且不得为布尔值")
    return number


@dataclass(frozen=True)
class ResearchDossier:
    candidate_id: str
    evidence_refs: tuple[str, ...]
    dataset_point_in_time: bool
    survivorship_free: bool
    out_of_sample_sharpe: float
    max_drawdown: float
    fold_count: int
    cost_stress_passed: bool
    no_lookahead: bool
    multiple_testing_controlled: bool
    reproducible: bool
    ashare_constraints: Mapping[str, bool]

    def __post_init__(self):
        if (not isinstance(self.candidate_id, str) or not self.candidate_id.strip()
                or self.candidate_id != self.candidate_id.strip() or len(self.candidate_id) > 128
                or any(ord(char) < 32 or ord(char) == 127 for char in self.candidate_id)):
            raise ValueError("candidate_id必须为规范的非空字符串")
        if (not isinstance(self.evidence_refs, tuple) or not self.evidence_refs
                or any(not isinstance(x, str) or not x.strip() or x != x.strip()
                       or len(x) > 512 or any(ord(char) < 32 or ord(char) == 127 for char in x)
                       for x in self.evidence_refs)
                or len(set(self.evidence_refs)) != len(self.evidence_refs)):
            raise ValueError("必须提供互不重复且规范化的可追溯证据引用")
        _finite_real(self.out_of_sample_sharpe, "OOS Sharpe")
        drawdown = _finite_real(self.max_drawdown, "max_drawdown")
        if not 0 <= drawdown <= 1:
            raise ValueError("max_drawdown必须为0到1之间的有限实数")
        if isinstance(self.fold_count, bool) or not isinstance(self.fold_count, int) or self.fold_count < 0:
            raise ValueError("fold_count无效")
        flags = (self.dataset_point_in_time, self.survivorship_free, self.cost_stress_passed,
                 self.no_lookahead, self.multiple_testing_controlled, self.reproducible)
        if any(type(flag) is not bool for flag in flags):
            raise ValueError("研究质量门槛标志必须为bool")
        required = {"t_plus_one", "price_limits", "suspensions", "fees", "slippage", "liquidity", "etf_lookthrough", "account_permissions"}
        if not isinstance(self.ashare_constraints, Mapping) or set(self.ashare_constraints) != required or any(type(v) is not bool for v in self.ashare_constraints.values()):
            raise ValueError("A股适配检查必须完整覆盖所有约束且为bool")
        # Frozen dataclasses do not freeze nested mappings. Snapshot the exact
        # validated A-share gate set so a caller cannot mutate the dossier later.
        object.__setattr__(self, "ashare_constraints",
                           MappingProxyType(dict(self.ashare_constraints)))

@dataclass(frozen=True)
class ReviewOpinion:
    role: str
    verdict: str
    reasons: tuple[str, ...]
    evidence_refs: tuple[str, ...]

@dataclass(frozen=True)
class PanelResult:
    candidate_id: str
    status: str
    opinions: tuple[ReviewOpinion, ...]
    executable: bool = False


def review_research_dossier(dossier: ResearchDossier) -> PanelResult:
    if not isinstance(dossier, ResearchDossier):
        raise TypeError("dossier必须为ResearchDossier")
    refs = tuple(dossier.evidence_refs)
    findings = []
    provenance = []
    if not dossier.dataset_point_in_time: provenance.append("数据不满足点时可用性")
    if not dossier.survivorship_free: provenance.append("数据存在幸存者偏差风险")
    findings.append(ReviewOpinion("provenance", "veto" if provenance else "support", tuple(provenance or ["数据点时与幸存者偏差标志通过"]), refs))
    stats = []
    if dossier.fold_count < 3: stats.append("走步折数少于3，统计稳定性不足")
    if dossier.out_of_sample_sharpe <= 0: stats.append("样本外Sharpe不大于0")
    if dossier.max_drawdown > 0.20: stats.append("样本外最大回撤超过研究门槛20%")
    findings.append(ReviewOpinion("statistics", "veto" if stats else "support", tuple(stats or ["样本外指标达到基础研究门槛"]), refs))
    micro = [f"A股适配缺少{key}验证" for key, passed in dossier.ashare_constraints.items() if not passed]
    findings.append(ReviewOpinion("ashare_microstructure", "veto" if micro else "support", tuple(micro or ["A股交易约束覆盖完整"]), refs))
    skeptic = []
    if not dossier.cost_stress_passed: skeptic.append("成本压力测试未通过")
    if not dossier.no_lookahead: skeptic.append("未能排除未来函数")
    if not dossier.multiple_testing_controlled: skeptic.append("未控制多重检验偏差")
    if not dossier.reproducible: skeptic.append("实验不可复现")
    findings.append(ReviewOpinion("skeptic", "veto" if skeptic else "support", tuple(skeptic or ["成本、泄漏、多重检验和复现检查通过"]), refs))
    status = "REJECTED" if any(x.verdict == "veto" for x in findings) else "RESEARCH_REVIEW_REQUIRED"
    return PanelResult(dossier.candidate_id, status, tuple(findings), False)

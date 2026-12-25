"""Auditable deterministic multilingual news/event analysis baseline.

This is a transparent rules engine, not a claim of production-grade LLM NLP.
It emits research-only hypotheses with explicit evidence and uncertainty.
"""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from typing import Mapping, Sequence

# Small, explainable starter lexicon. Production coverage requires curated vocabularies.
EVENT_TERMS = {
    "MONETARY_POLICY": ("利率", "降息", "加息", "货币政策", "rate cut", "rate hike", "monetary policy", "interest rate"),
    "FISCAL_POLICY": ("财政刺激", "财政政策", "专项债", "补贴", "fiscal stimulus", "budget", "subsidy"),
    "REGULATION": ("监管", "规则修订", "处罚", "regulation", "regulatory", "sanction"),
    "TRADE_POLICY": ("关税", "出口管制", "贸易限制", "tariff", "export control", "trade restriction"),
    "SUPPLY_CHAIN": ("供应链", "断供", "产能", "supply chain", "shortage", "capacity"),
    "CORPORATE": ("业绩预告", "订单", "回购", "增持", "earnings", "contract", "buyback"),
    "GEOPOLITICAL": ("制裁", "冲突", "战争", "地缘", "sanction", "conflict", "geopolitical"),
}
POSITIVE = ("降息", "补贴", "增长", "超预期", "订单增加", "扩产", "buyback", "beat", "growth", "subsidy")
NEGATIVE = ("加息", "制裁", "处罚", "下滑", "低于预期", "断供", "shortage", "sanction", "miss", "fine")
UNCERTAIN = ("传闻", "据称", "可能", "未证实", "rumor", "alleged", "may", "unconfirmed")

@dataclass(frozen=True)
class NewsAnalysis:
    event_type: str
    direction: int
    impact_strength: float
    confidence: float
    novelty: float
    uncertainty: float
    a_share_relevance: float
    affected_instruments: tuple[str, ...]
    evidence_terms: tuple[str, ...]
    content_sha256: str
    research_only: bool = True
    executable: bool = False


def analyze_news(*, title: str, summary: str, aliases: Mapping[str, Sequence[str]],
                 source_trust: str, is_official: bool, prior_story_hashes: Sequence[str] = ()) -> NewsAnalysis:
    if not isinstance(title, str) or not title.strip() or not isinstance(summary, str):
        raise ValueError("新闻标题不能为空，摘要必须为字符串")
    if source_trust not in {"OFFICIAL", "VERIFIED_MEDIA", "AGGREGATOR", "UNVERIFIED"}:
        raise ValueError("来源可信等级无效")
    if not isinstance(aliases, Mapping):
        raise ValueError("aliases必须为证券代码到别名序列的映射")
    for instrument, names in aliases.items():
        if not isinstance(instrument, str) or not instrument.strip():
            raise ValueError("证券代码不能为空")
        if isinstance(names, (str, bytes)) or not isinstance(names, Sequence) or not names:
            raise ValueError("每个证券代码必须对应非空别名序列，不能直接传字符串")
        if any(not isinstance(alias, str) or not alias.strip() for alias in names):
            raise ValueError("证券别名必须为非空字符串")
    text = f"{title} {summary}".casefold()
    digest = sha256(text.encode("utf-8")).hexdigest()
    hits = {kind: tuple(term for term in terms if term.casefold() in text) for kind, terms in EVENT_TERMS.items()}
    matched = [(kind, terms) for kind, terms in hits.items() if terms]
    event_type, terms = max(matched, key=lambda x: (len(x[1]), x[0])) if matched else ("UNCLASSIFIED", ())
    pos = tuple(x for x in POSITIVE if x.casefold() in text)
    neg = tuple(x for x in NEGATIVE if x.casefold() in text)
    direction = 1 if len(pos) > len(neg) else -1 if len(neg) > len(pos) else 0
    uncertain_terms = tuple(x for x in UNCERTAIN if x.casefold() in text)
    trust = {"OFFICIAL": 1.0, "VERIFIED_MEDIA": 0.8, "AGGREGATOR": 0.55, "UNVERIFIED": 0.2}[source_trust]
    confidence = min(0.95, trust * (0.45 + 0.1 * min(len(terms), 3)))
    if not is_official and source_trust == "OFFICIAL": confidence = min(confidence, 0.85)
    uncertainty = min(1.0, 0.25 + 0.2 * len(uncertain_terms) + (0.25 if direction == 0 else 0.0) + (0.2 if source_trust == "UNVERIFIED" else 0.0))
    prior = set(prior_story_hashes)
    novelty = 0.0 if digest in prior else 1.0
    mapped = []
    for instrument, names in aliases.items():
        if any(str(alias).casefold() in text for alias in names): mapped.append(instrument.upper())
    relevance = min(1.0, 0.35 + 0.15 * len(mapped)) if mapped else 0.15
    impact = min(1.0, 0.2 + 0.2 * len(terms) + 0.15 * (len(pos) + len(neg)))
    if uncertain_terms: impact *= 0.7
    return NewsAnalysis(event_type, direction, round(impact, 4), round(confidence, 4), novelty,
        round(uncertainty, 4), round(relevance, 4), tuple(sorted(set(mapped))),
        tuple(dict.fromkeys(terms + pos + neg + uncertain_terms)), digest)

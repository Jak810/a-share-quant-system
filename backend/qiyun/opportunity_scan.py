"""Explainable opportunity ranking over caller-supplied, validated A-share snapshots.
This module does not fetch the whole market, infer limit states, or place orders.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Mapping, Sequence

from .breadth import MarketBreadth, SectorStrength, calculate_market_breadth, rank_sector_strength
from .data_ingest import DataBatch
from .universe import (
    ScanConfig, SecurityAttributePeriod, SecurityMasterRecord, UniverseCandidate, scan_universe,
)


@dataclass(frozen=True)
class OpportunityScanConfig:
    universe: ScanConfig = ScanConfig()
    min_market_coverage: float = 0.90
    min_sector_constituents: int = 3
    max_results: int = 30
    def __post_init__(self):
        if not isfinite(self.min_market_coverage) or not 0 < self.min_market_coverage <= 1:
            raise ValueError("市场覆盖率阈值必须在(0,1]之间")
        if self.min_sector_constituents < 1 or self.max_results < 1:
            raise ValueError("行业最小成分数和结果数量必须为正整数")


@dataclass(frozen=True)
class RankedOpportunity:
    rank: int
    code: str
    name: str
    industry: str
    close: float
    score: float
    universe_score: float
    sector_relative_strength_pct: float | None
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class OpportunityScanReport:
    as_of: date
    source: str
    batch_sha256: str
    universe_input_count: int
    active_master_count: int
    snapshot_count: int
    coverage_ratio: float
    coverage_passed: bool
    breadth: MarketBreadth
    sector_strength: tuple[SectorStrength, ...]
    opportunities: tuple[RankedOpportunity, ...]
    warnings: tuple[str, ...]
    decision_status: str


def scan_opportunities(batch: DataBatch,
                       security_master: Sequence[SecurityMasterRecord],
                       market_snapshot: Sequence[Mapping],
                       config: OpportunityScanConfig = OpportunityScanConfig(),
                       historical_attributes: Sequence[SecurityAttributePeriod] | None = None,
                       require_point_in_time_attributes: bool = False) -> OpportunityScanReport:
    """Combine screened names, market breadth and sector strength transparently.

    ``market_snapshot`` must contain one row per security for the same session,
    with explicit change_pct/amount/suspended/limit_up/limit_down fields.
    Coverage is measured against active, listed, non-delisted master records.
    """
    if not market_snapshot:
        raise ValueError("全市场快照为空，不能生成机会扫描报告")
    codes = [str(r.get("code", "")).strip() for r in market_snapshot]
    if any(not c for c in codes):
        raise ValueError("市场快照存在空证券代码")
    if len(set(codes)) != len(codes):
        raise ValueError("市场快照存在重复证券代码")
    as_of = max(b.timestamp.date() for b in batch.bars)
    if any(str(r.get("date", as_of.isoformat())) != as_of.isoformat() for r in market_snapshot):
        raise ValueError("市场快照日期必须与行情批次最新交易日一致")
    master_by_code = {x.code: x for x in security_master}
    if len(master_by_code) != len(security_master):
        raise ValueError("证券主数据存在重复代码")
    active = {x.code for x in security_master if x.active and x.listed_on <= as_of
              and (x.delisted_on is None or as_of <= x.delisted_on)}
    if not active:
        raise ValueError("指定日期没有有效证券主数据")
    unknown = set(codes) - set(master_by_code)
    if unknown:
        raise ValueError(f"快照含证券主数据未知代码: {','.join(sorted(unknown)[:5])}")
    outside = set(codes) - active
    if outside:
        raise ValueError(f"快照含指定日期非上市证券: {','.join(sorted(outside)[:5])}")
    coverage = len(set(codes) & active) / len(active)
    passed = coverage >= config.min_market_coverage

    # Require explicit fields; breadth module validates values and limit flags.
    breadth = calculate_market_breadth(market_snapshot)
    sector_map = {x.code: x.industry for x in security_master if x.code in active}
    sectors = rank_sector_strength(market_snapshot, sector_map,
        market_average_change_pct=breadth.median_change_pct or 0.0,
        min_constituents=config.min_sector_constituents)
    sector_by_name = {x.sector: x for x in sectors}
    universe = scan_universe(
        batch, security_master, config.universe,
        historical_attributes=historical_attributes,
        require_point_in_time_attributes=require_point_in_time_attributes,
    )
    ranked = []
    for item in universe.candidates:
        sector = sector_by_name.get(item.industry)
        rel = sector.relative_strength_pct if sector else None
        # Ranking blend is a transparent heuristic, not a fitted predictive model.
        sector_component = max(0.0, min(100.0, 50.0 + (rel or 0.0) * 5.0))
        breadth_component = (breadth.advance_ratio or 0.0) * 100.0
        score = round(item.score * 0.65 + sector_component * 0.20 + breadth_component * 0.15, 2)
        evidence = list(item.evidence)
        evidence.append(f"行业相对强度={rel:.2f}%" if rel is not None else "行业强度证据不足")
        evidence.append(f"市场上涨比例={breadth.advance_ratio:.2%}" if breadth.advance_ratio is not None else "市场宽度不可用")
        evidence.append(f"启发式综合评分={score:.2f}；非收益预测")
        ranked.append((score, item, rel, tuple(evidence)))
    ranked.sort(key=lambda x: (-x[0], x[1].code))
    opportunities = tuple(RankedOpportunity(i + 1, item.code, item.name, item.industry,
        item.close, score, item.score, rel, evidence)
        for i, (score, item, rel, evidence) in enumerate(ranked[:config.max_results]))
    warnings = list(breadth.warnings)
    if not passed:
        warnings.append(f"市场快照覆盖率不足：{coverage:.2%}，要求至少{config.min_market_coverage:.2%}")
    if len(codes) < 100:
        warnings.append("输入快照少于100只证券，不得称为全A股扫描")
    if not sectors:
        warnings.append("行业成分数量不足，未形成可靠行业排名")
    if not opportunities:
        warnings.append("没有通过基础流动性、历史长度和波动率筛选的候选")
    return OpportunityScanReport(as_of, batch.source, batch.sha256, universe.input_codes,
        len(active), len(codes), round(coverage, 6), passed, breadth, sectors,
        opportunities, tuple(warnings), "RESEARCH_ONLY" if passed else "BLOCKED_INCOMPLETE_COVERAGE")

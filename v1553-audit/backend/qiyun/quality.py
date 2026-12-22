"""Fail-closed historical market-data quality audits."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Sequence
from .data_ingest import OHLCVBar

@dataclass(frozen=True)
class CoverageReport:
    source: str
    expected_rows: int
    observed_rows: int
    missing: tuple[tuple[str, str], ...]
    unexpected: tuple[tuple[str, str], ...]
    duplicate_keys: tuple[tuple[str, str], ...]
    @property
    def complete(self) -> bool:
        return not (self.missing or self.unexpected or self.duplicate_keys)

@dataclass(frozen=True)
class QualityIssue:
    code: str
    category: str
    detail: str

@dataclass(frozen=True)
class ReconciliationReport:
    source_a: str
    source_b: str
    compared_rows: int
    mismatches: tuple[QualityIssue, ...]
    unmatched_a: tuple[tuple[str, str], ...]
    unmatched_b: tuple[tuple[str, str], ...]
    @property
    def matched(self) -> bool:
        return not (self.mismatches or self.unmatched_a or self.unmatched_b)

def audit_coverage(bars: Sequence[OHLCVBar], codes: Sequence[str],
                   expected_sessions: Sequence[str], source: str) -> CoverageReport:
    """Compare observations with caller-supplied trusted ISO trading sessions."""
    if not source.strip() or not codes or len(set(codes)) != len(codes):
        raise ValueError("数据源和不重复证券列表不能为空")
    if not expected_sessions or len(set(expected_sessions)) != len(expected_sessions):
        raise ValueError("预期交易日列表不能为空且不能重复")
    for day in expected_sessions:
        date.fromisoformat(day)
    code_set, day_set = set(codes), set(expected_sessions)
    observed, duplicates = set(), set()
    for bar in bars:
        if bar.source != source or bar.code not in code_set:
            continue
        key = (bar.code, bar.timestamp.date().isoformat())
        if key in observed: duplicates.add(key)
        observed.add(key)
    expected = {(code, day) for code in code_set for day in day_set}
    return CoverageReport(source, len(expected), len(observed), tuple(sorted(expected-observed)),
                          tuple(sorted(observed-expected)), tuple(sorted(duplicates)))

def reconcile_sources(bars_a: Sequence[OHLCVBar], bars_b: Sequence[OHLCVBar],
                      source_a: str, source_b: str, price_tolerance: float = 0.0001,
                      volume_tolerance: float = 0.01, amount_tolerance: float = 0.01) -> ReconciliationReport:
    """Compare two providers; never silently choose a winner."""
    if not source_a.strip() or not source_b.strip() or source_a == source_b:
        raise ValueError("必须指定两个不同且非空的数据来源")
    tolerances = (price_tolerance, volume_tolerance, amount_tolerance)
    if any(not isfinite(x) or x < 0 for x in tolerances):
        raise ValueError("容差必须是有限非负数")
    def indexed(rows, source):
        out = {}
        for bar in rows:
            if bar.source != source: continue
            key = (bar.code, bar.timestamp, bar.adjustment_basis)
            if key in out: raise ValueError(f"同一来源存在重复行情: {bar.code} {bar.timestamp}")
            out[key] = bar
        return out
    a, b = indexed(bars_a, source_a), indexed(bars_b, source_b)
    common = sorted(set(a)&set(b), key=lambda k:(k[1],k[0],k[2]))
    issues = []
    fields = (("open",price_tolerance),("high",price_tolerance),("low",price_tolerance),
              ("close",price_tolerance),("volume",volume_tolerance),("amount",amount_tolerance))
    for key in common:
        xbar,ybar=a[key],b[key]
        for field,tol in fields:
            x,y=getattr(xbar,field),getattr(ybar,field)
            if abs(x-y)>tol*max(abs(x),abs(y),1.0):
                issues.append(QualityIssue(key[0],"value_mismatch",
                    f"{key[1].date()} {field}: {source_a}={x}, {source_b}={y}"))
        for field in ("suspended","limit_up","limit_down"):
            if getattr(xbar,field)!=getattr(ybar,field):
                issues.append(QualityIssue(key[0],"rule_flag_mismatch",
                    f"{key[1].date()} {field}: 两数据源不一致"))
    return ReconciliationReport(source_a,source_b,len(common),tuple(issues),
        tuple(sorted((k[0],k[1].date().isoformat()) for k in set(a)-set(b))),
        tuple(sorted((k[0],k[1].date().isoformat()) for k in set(b)-set(a))))

def require_research_grade(coverage: CoverageReport,
                           reconciliation: ReconciliationReport | None = None) -> None:
    if not coverage.complete:
        raise ValueError("行情覆盖不完整或含异常日期，禁止进入正式研究")
    if reconciliation is not None and not reconciliation.matched:
        raise ValueError("双数据源存在缺失或差异，禁止进入正式研究")

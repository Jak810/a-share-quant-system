"""Deterministic screening over caller-supplied, provenance-tagged A-share bars.
No vendor fetching, exchange-rule inference, or broker execution is performed.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
from statistics import mean, pstdev
from typing import Sequence
from .data_ingest import DataBatch, OHLCVBar

@dataclass(frozen=True)
class SecurityMasterRecord:
    code: str
    name: str
    exchange: str
    board: str
    industry: str
    listed_on: date
    delisted_on: date | None = None
    is_st: bool = False
    is_etf: bool = False
    active: bool = True
    def __post_init__(self):
        fields = (self.code, self.name, self.exchange, self.board, self.industry)
        if any(not isinstance(value, str) or not value.strip() for value in fields):
            raise ValueError("证券主数据代码、名称、交易所、板块和行业必须为非空字符串")
        if self.exchange not in {"SSE","SZSE","BSE"}:
            raise ValueError("交易所必须明确为SSE/SZSE/BSE")
        if type(self.listed_on) is not date:
            raise ValueError("上市日期必须为date")
        if self.delisted_on is not None and type(self.delisted_on) is not date:
            raise ValueError("退市日期必须为date或None")
        if any(type(value) is not bool for value in (self.is_st, self.is_etf, self.active)):
            raise ValueError("ST、ETF和active状态必须为bool")
        if self.delisted_on is not None and self.delisted_on < self.listed_on:
            raise ValueError("退市日期不能早于上市日期")

@dataclass(frozen=True)
class ScanConfig:
    lookback_sessions: int = 20
    min_history_sessions: int = 21
    min_average_amount: float = 20_000_000.0
    max_daily_volatility: float = 0.12
    include_etf: bool = False
    exclude_st: bool = True
    def __post_init__(self):
        if self.lookback_sessions < 2 or self.min_history_sessions < self.lookback_sessions+1:
            raise ValueError("历史窗口至少需要lookback_sessions+1个交易日")
        if not isfinite(self.min_average_amount) or self.min_average_amount < 0:
            raise ValueError("最低日均成交额必须是有限非负数")
        if not isfinite(self.max_daily_volatility) or self.max_daily_volatility <= 0:
            raise ValueError("最大日波动率必须是有限正数")

@dataclass(frozen=True)
class UniverseCandidate:
    code: str; name: str; industry: str; as_of: datetime; close: float
    return_lookback: float; average_amount: float; daily_volatility: float
    score: float; evidence: tuple[str,...]

@dataclass(frozen=True)
class UniverseScanReport:
    source: str; batch_sha256: str; adjustment_basis: str; as_of: datetime
    input_codes: int; eligible_count: int; excluded: dict[str,int]
    candidates: tuple[UniverseCandidate,...]

def scan_universe(batch: DataBatch, security_master: Sequence[SecurityMasterRecord],
                  config: ScanConfig=ScanConfig(), as_of: datetime|None=None) -> UniverseScanReport:
    """Rank eligible supplied securities using transparent momentum/liquidity/stability proxies."""
    if not batch.bars: raise ValueError("行情批次不能为空")
    latest=max(b.timestamp for b in batch.bars); cutoff=as_of or latest
    if cutoff.tzinfo is None or cutoff.utcoffset() is None: raise ValueError("扫描时点必须带时区")
    if cutoff < latest: raise ValueError("扫描时点不能早于批次中最新行情时间")
    master={}
    for item in security_master:
        if item.code in master: raise ValueError(f"证券主数据重复代码: {item.code}")
        master[item.code]=item
    grouped: dict[str,list[OHLCVBar]]={}
    for bar in batch.bars:
        if bar.timestamp <= cutoff: grouped.setdefault(bar.code,[]).append(bar)
    reasons=("missing_master","inactive_or_not_listed","st","etf","suspended","insufficient_history","low_liquidity","high_volatility")
    excluded={k:0 for k in reasons}; candidates=[]
    for code,rows in sorted(grouped.items()):
        rec=master.get(code)
        if rec is None: excluded["missing_master"]+=1; continue
        rows=sorted(rows,key=lambda b:b.timestamp); last=rows[-1]; day=last.timestamp.date()
        # `active` describes the security master’s current status, not its
        # status at the historical scan date. A currently delisted security
        # remains part of the point-in-time universe before its delisting date.
        # If it is inactive but has no effective delisting date, lifecycle
        # history is incomplete and the record remains excluded.
        lifecycle_unknown = not rec.active and rec.delisted_on is None
        before_listing = day < rec.listed_on
        after_delisting = rec.delisted_on is not None and day > rec.delisted_on
        if lifecycle_unknown or before_listing or after_delisting:
            excluded["inactive_or_not_listed"]+=1; continue
        if config.exclude_st and rec.is_st: excluded["st"]+=1; continue
        if rec.is_etf and not config.include_etf: excluded["etf"]+=1; continue
        if last.suspended or last.volume<=0 or last.amount<=0: excluded["suspended"]+=1; continue
        if len(rows)<config.min_history_sessions: excluded["insufficient_history"]+=1; continue
        window=rows[-(config.lookback_sessions+1):]
        rets=[window[i].close/window[i-1].close-1 for i in range(1,len(window))]
        avg_amount=mean(x.amount for x in window[1:]); vol=pstdev(rets) if len(rets)>1 else 0.0
        if avg_amount<config.min_average_amount: excluded["low_liquidity"]+=1; continue
        if vol>config.max_daily_volatility: excluded["high_volatility"]+=1; continue
        total=window[-1].close/window[0].close-1
        # Heuristic ranking only; weights are not fitted or claimed to predict alpha.
        momentum=max(0.0,min(1.0,(total+0.10)/0.30))*60
        liquidity=min(1.0,avg_amount/max(config.min_average_amount*5,1.0))*25
        stability=max(0.0,1.0-vol/config.max_daily_volatility)*15
        score=round(momentum+liquidity+stability,2)
        candidates.append(UniverseCandidate(code,rec.name,rec.industry,last.timestamp,last.close,
            round(total,6),round(avg_amount,2),round(vol,6),score,
            (f"{config.lookback_sessions}区间收益={total:.2%}",f"区间日均成交额={avg_amount:.0f}",
             f"日收益波动率={vol:.2%}",f"数据来源={batch.source};批次={batch.sha256[:12]}")))
    candidates.sort(key=lambda x:(-x.score,x.code))
    return UniverseScanReport(batch.source,batch.sha256,batch.adjustment_basis,latest,
                              len(grouped),len(candidates),excluded,tuple(candidates))

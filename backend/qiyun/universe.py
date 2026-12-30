"""Deterministic screening over caller-supplied, provenance-tagged A-share bars.
No vendor fetching, exchange-rule inference, or broker execution is performed.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
import re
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
class SecurityAttributePeriod:
    """Effective-dated attributes; source/hash are provenance, not authentication.

    effective_to is exclusive. A configured trust/signature verifier and
    retrieval/availability-time manifest are still required before these
    records can support candidate-grade research.
    """
    code: str
    effective_from: date
    effective_to: date | None
    board: str
    industry: str
    is_st: bool
    is_etf: bool
    source: str
    source_sha256: str

    def __post_init__(self):
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("历史属性证券代码必须为非空字符串")
        if type(self.effective_from) is not date:
            raise ValueError("历史属性生效起始日必须为date")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise ValueError("历史属性生效结束日必须为date或None")
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("历史属性有效区间必须为非空左闭右开区间")
        if any(not isinstance(value, str) or not value.strip() for value in (self.board, self.industry, self.source)):
            raise ValueError("历史属性板块、行业和来源必须为非空字符串")
        if type(self.is_st) is not bool or type(self.is_etf) is not bool:
            raise ValueError("历史属性ST和ETF标志必须为bool")
        if re.fullmatch(r"[0-9a-f]{64}", self.source_sha256) is None:
            raise ValueError("历史属性来源必须绑定SHA-256摘要")

KNOWN_BOARDS = frozenset({"MAIN", "STAR", "CHINEXT", "BSE", "ETF"})


@dataclass(frozen=True)
class ScanConfig:
    lookback_sessions: int = 20
    min_history_sessions: int = 21
    min_average_amount: float = 20_000_000.0
    max_daily_volatility: float = 0.12
    include_etf: bool = False
    exclude_st: bool = True
    min_listing_calendar_days: int = 0
    allowed_boards: tuple[str, ...] | None = None
    require_board_rules: bool = False
    def __post_init__(self):
        if self.lookback_sessions < 2 or self.min_history_sessions < self.lookback_sessions+1:
            raise ValueError("历史窗口至少需要lookback_sessions+1个交易日")
        if not isfinite(self.min_average_amount) or self.min_average_amount < 0:
            raise ValueError("最低日均成交额必须是有限非负数")
        if not isfinite(self.max_daily_volatility) or self.max_daily_volatility <= 0:
            raise ValueError("最大日波动率必须是有限正数")
        if isinstance(self.min_listing_calendar_days, bool) or not isinstance(self.min_listing_calendar_days, int) or self.min_listing_calendar_days < 0:
            raise ValueError("最短上市日历天数必须为非负整数")
        if type(self.require_board_rules) is not bool:
            raise ValueError("require_board_rules必须为bool")
        if self.allowed_boards is not None:
            if (not isinstance(self.allowed_boards, tuple) or not self.allowed_boards
                    or any(board not in KNOWN_BOARDS for board in self.allowed_boards)
                    or len(set(self.allowed_boards)) != len(self.allowed_boards)):
                raise ValueError("允许板块必须为已知且不重复的板块元组")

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
                  config: ScanConfig=ScanConfig(), as_of: datetime|None=None,
                  historical_attributes: Sequence[SecurityAttributePeriod] | None = None,
                  require_point_in_time_attributes: bool = False) -> UniverseScanReport:
    """Rank eligible supplied securities using transparent momentum/liquidity/stability proxies."""
    if not batch.bars: raise ValueError("行情批次不能为空")
    latest=max(b.timestamp for b in batch.bars); cutoff=as_of or latest
    if cutoff.tzinfo is None or cutoff.utcoffset() is None: raise ValueError("扫描时点必须带时区")
    if cutoff < latest: raise ValueError("扫描时点不能早于批次中最新行情时间")
    if type(require_point_in_time_attributes) is not bool:
        raise ValueError("require_point_in_time_attributes必须为bool")
    if historical_attributes is not None and (
            not isinstance(historical_attributes, Sequence)
            or isinstance(historical_attributes, (str, bytes))
            or any(not isinstance(item, SecurityAttributePeriod) for item in historical_attributes)):
        raise TypeError("historical_attributes必须为SecurityAttributePeriod序列")
    attributes_by_code: dict[str, list[SecurityAttributePeriod]] = {}
    for item in historical_attributes or ():
        attributes_by_code.setdefault(item.code, []).append(item)
    for code, periods in attributes_by_code.items():
        ordered_periods = sorted(periods, key=lambda item: item.effective_from)
        for previous, current in zip(ordered_periods, ordered_periods[1:]):
            if previous.effective_to is None or previous.effective_to > current.effective_from:
                raise ValueError(f"历史属性有效区间重叠: {code}")
        attributes_by_code[code] = ordered_periods
    master = {}
    for item in security_master:
        if item.code in master:
            raise ValueError(f"证券主数据重复代码: {item.code}")
        master[item.code] = item
    grouped: dict[str,list[OHLCVBar]]={}
    for bar in batch.bars:
        if bar.timestamp <= cutoff: grouped.setdefault(bar.code,[]).append(bar)
    reasons=("missing_master","inactive_or_not_listed","historical_attributes_missing","st","etf","suspended","listing_age","board","board_rules","insufficient_history","low_liquidity","high_volatility")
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
        matching_attributes = [
            item for item in attributes_by_code.get(code, ())
            if item.effective_from <= day
            and (item.effective_to is None or day < item.effective_to)
        ]
        if len(matching_attributes) > 1:
            raise ValueError(f"历史属性查询出现重叠记录: {code}")
        if matching_attributes:
            attributes = matching_attributes[0]
            industry = attributes.industry
            is_st, is_etf = attributes.is_st, attributes.is_etf
            attribute_evidence = (
                f"历史属性={attributes.effective_from.isoformat()}至"
                f"{attributes.effective_to.isoformat() if attributes.effective_to else '开放区间'};"
                f"来源标识={attributes.source};内容摘要={attributes.source_sha256};签名未验证"
            )
        elif require_point_in_time_attributes:
            excluded["historical_attributes_missing"] += 1
            continue
        else:
            industry = rec.industry
            is_st, is_etf = rec.is_st, rec.is_etf
            attribute_evidence = "属性口径=静态证券主数据快照（仅探索性，不可用于候选级历史结论）"
        if config.exclude_st and is_st: excluded["st"]+=1; continue
        if is_etf and not config.include_etf: excluded["etf"]+=1; continue
        if last.suspended or last.volume<=0 or last.amount<=0: excluded["suspended"]+=1; continue
        if config.min_listing_calendar_days and (day - rec.listed_on).days < config.min_listing_calendar_days:
            excluded["listing_age"] += 1
            continue
        board = attributes.board if matching_attributes else rec.board
        if config.allowed_boards is not None and board not in config.allowed_boards:
            excluded["board"] += 1
            continue
        if config.require_board_rules:
            from .market_rules import resolve_instrument_rule
            try:
                if is_etf:
                    if board not in KNOWN_BOARDS:
                        raise ValueError("ETF板块未知")
                else:
                    resolve_instrument_rule(
                        code=code, board=board, is_etf=False, is_st=is_st,
                        as_of=day, source="universe_scan",
                    )
            except ValueError:
                excluded["board_rules"] += 1
                continue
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
        candidates.append(UniverseCandidate(code,rec.name,industry,last.timestamp,last.close,
            round(total,6),round(avg_amount,2),round(vol,6),score,
            (f"{config.lookback_sessions}区间收益={total:.2%}",f"区间日均成交额={avg_amount:.0f}",
             f"日收益波动率={vol:.2%}",attribute_evidence,
             f"数据来源={batch.source};批次={batch.sha256[:12]}")))
    candidates.sort(key=lambda x:(-x.score,x.code))
    return UniverseScanReport(batch.source,batch.sha256,batch.adjustment_basis,latest,
                              len(grouped),len(candidates),excluded,tuple(candidates))

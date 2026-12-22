"""Strict provenance-preserving CSV ingestion; not a vendor connector."""
from __future__ import annotations
import csv, hashlib, io, math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REQUIRED_COLUMNS = {"code", "timestamp", "open", "high", "low", "close", "volume", "amount", "source", "adjustment_basis", "suspended", "limit_up", "limit_down"}

def _bool(value: str, field: str) -> bool:
    v = value.strip().lower()
    if v in {"1", "true", "yes"}: return True
    if v in {"0", "false", "no"}: return False
    raise ValueError(f"{field}必须明确填写true/false或1/0")

def _num(value: str, field: str, positive: bool = False) -> float:
    try: x = float(value)
    except (TypeError, ValueError) as e: raise ValueError(f"{field}不是有效数字") from e
    if not math.isfinite(x) or x < 0 or (positive and x <= 0): raise ValueError(f"{field}必须是有限{'正' if positive else '非负'}数")
    return x

@dataclass(frozen=True)
class OHLCVBar:
    code: str; timestamp: datetime; open: float; high: float; low: float; close: float
    volume: float; amount: float; source: str; adjustment_basis: str
    suspended: bool; limit_up: bool; limit_down: bool
    def __post_init__(self):
        if not self.code.strip() or not self.source.strip(): raise ValueError("证券代码和数据来源不能为空")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None: raise ValueError("行情时间必须带时区")
        if self.adjustment_basis not in {"raw", "forward", "backward"}: raise ValueError("复权口径仅允许raw/forward/backward")
        if any(not math.isfinite(x) or x <= 0 for x in (self.open,self.high,self.low,self.close)): raise ValueError("OHLC必须是有限正数")
        if self.high < max(self.open,self.close,self.low) or self.low > min(self.open,self.close,self.high): raise ValueError("OHLC价格关系不成立")
        if not math.isfinite(self.volume) or self.volume < 0 or not math.isfinite(self.amount) or self.amount < 0: raise ValueError("成交量和成交额必须是有限非负数")
        if self.suspended and (self.volume != 0 or self.amount != 0): raise ValueError("停牌记录必须使用零成交量和零成交额")
        if self.limit_up and self.limit_down: raise ValueError("不能同时标记涨停和跌停")

@dataclass(frozen=True)
class DataBatch:
    bars: tuple[OHLCVBar,...]; source: str; sha256: str; row_count: int; adjustment_basis: str
    @property
    def codes(self): return tuple(sorted({b.code for b in self.bars}))
    @property
    def timestamps(self): return tuple(sorted({b.timestamp for b in self.bars}))

def load_ohlcv_csv_text(content: str, expected_source: str | None = None) -> DataBatch:
    if not content.strip(): raise ValueError("CSV内容不能为空")
    digest = hashlib.sha256(content.encode("utf-8-sig")).hexdigest()
    reader = csv.DictReader(io.StringIO(content))
    if reader.fieldnames is None: raise ValueError("CSV缺少表头")
    missing = REQUIRED_COLUMNS - set(reader.fieldnames)
    if missing: raise ValueError(f"CSV缺少必要字段: {','.join(sorted(missing))}")
    bars=[]; seen=set(); sources=set(); bases=set()
    for line,row in enumerate(reader,2):
        try:
            ts=datetime.fromisoformat(row["timestamp"].strip().replace("Z","+00:00"))
            b=OHLCVBar(row["code"].strip(),ts,_num(row["open"],"open",True),_num(row["high"],"high",True),_num(row["low"],"low",True),_num(row["close"],"close",True),_num(row["volume"],"volume"),_num(row["amount"],"amount"),row["source"].strip(),row["adjustment_basis"].strip().lower(),_bool(row["suspended"],"suspended"),_bool(row["limit_up"],"limit_up"),_bool(row["limit_down"],"limit_down"))
        except Exception as e: raise ValueError(f"CSV第{line}行无效: {e}") from e
        key=(b.code,b.timestamp)
        if key in seen: raise ValueError(f"CSV第{line}行存在重复证券与时间")
        seen.add(key); sources.add(b.source); bases.add(b.adjustment_basis); bars.append(b)
    if not bars: raise ValueError("CSV没有数据行")
    if len(sources)!=1: raise ValueError("单个批次不得混用多个数据来源")
    if expected_source is not None and sources!={expected_source}: raise ValueError("实际来源与调用方声明不一致")
    if len(bases)!=1: raise ValueError("单个批次不得混用不同复权口径")
    bars.sort(key=lambda b:(b.timestamp,b.code))
    return DataBatch(tuple(bars),next(iter(sources)),digest,len(bars),next(iter(bases)))

def load_ohlcv_csv(path: str | Path, expected_source: str | None = None) -> DataBatch:
    return load_ohlcv_csv_text(Path(path).read_text(encoding="utf-8-sig"),expected_source)

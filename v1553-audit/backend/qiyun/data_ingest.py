"""Strict provenance-preserving CSV ingestion; not a vendor connector."""
from __future__ import annotations
import csv, hashlib, io, math, re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REQUIRED_COLUMNS = {"code", "timestamp", "open", "high", "low", "close", "volume", "amount", "source", "adjustment_basis", "suspended", "limit_up", "limit_down"}
OHLCV_SCHEMA_DESCRIPTOR = (
    "qiyun.ohlcv.daily.v1|code:str|timestamp:aware-datetime|"
    "open:finite-positive|high:finite-positive|low:finite-positive|close:finite-positive|"
    "volume:finite-nonnegative-shares|amount:finite-nonnegative-cny|source:str|"
    "adjustment_basis:raw-forward-backward|suspended:bool|limit_up:bool|limit_down:bool"
)
OHLCV_SCHEMA_SHA256 = hashlib.sha256(OHLCV_SCHEMA_DESCRIPTOR.encode("utf-8")).hexdigest()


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
        if (not isinstance(self.code, str) or not self.code
                or self.code != self.code.strip() or len(self.code) > 32
                or re.fullmatch(r"[A-Za-z0-9._-]+", self.code) is None):
            raise ValueError("证券代码必须为规范化ASCII标识")
        if (not isinstance(self.source, str) or not self.source
                or self.source != self.source.strip() or len(self.source) > 128
                or any(ord(char) < 32 or ord(char) == 127 for char in self.source)):
            raise ValueError("数据来源必须为规范化非空标识")
        if not isinstance(self.timestamp, datetime):
            raise ValueError("行情时间必须为datetime")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("行情时间必须带时区")
        if self.adjustment_basis not in {"raw", "forward", "backward"}:
            raise ValueError("复权口径仅允许raw/forward/backward")
        numeric = (self.open, self.high, self.low, self.close, self.volume, self.amount)
        if any(isinstance(value, bool) for value in numeric):
            raise ValueError("行情数值字段不得使用bool")
        try:
            finite = all(math.isfinite(value) for value in numeric)
        except (TypeError, ValueError):
            finite = False
        if not finite:
            raise ValueError("行情数值字段必须为有限数字")
        if any(value <= 0 for value in (self.open, self.high, self.low, self.close)):
            raise ValueError("OHLC必须是有限正数")
        if self.high < max(self.open,self.close,self.low) or self.low > min(self.open,self.close,self.high):
            raise ValueError("OHLC价格关系不成立")
        if self.volume < 0 or self.amount < 0:
            raise ValueError("成交量和成交额必须是有限非负数")
        if any(type(flag) is not bool for flag in (self.suspended, self.limit_up, self.limit_down)):
            raise ValueError("停牌/涨跌停标志必须为bool")
        if self.suspended and (self.volume != 0 or self.amount != 0):
            raise ValueError("停牌记录必须使用零成交量和零成交额")
        if self.limit_up and self.limit_down:
            raise ValueError("不能同时标记涨停和跌停")

@dataclass(frozen=True)
class DataBatch:
    bars: tuple[OHLCVBar,...]; source: str; sha256: str; row_count: int; adjustment_basis: str
    def __post_init__(self):
        if not isinstance(self.bars, tuple) or not self.bars or any(
                not isinstance(bar, OHLCVBar) for bar in self.bars):
            raise ValueError("DataBatch必须包含非空OHLCVBar元组")
        if (not isinstance(self.source, str) or not self.source
                or self.source != self.source.strip() or len(self.source) > 128):
            raise ValueError("DataBatch来源标识无效")
        if (not isinstance(self.sha256, str) or re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None):
            raise ValueError("DataBatch必须绑定规范SHA-256摘要")
        if isinstance(self.row_count, bool) or not isinstance(self.row_count, int) or self.row_count != len(self.bars):
            raise ValueError("DataBatch行数必须与bars完全一致")
        if self.adjustment_basis not in {"raw", "forward", "backward"}:
            raise ValueError("DataBatch复权口径无效")
        keys = [(bar.code, bar.timestamp) for bar in self.bars]
        if len(set(keys)) != len(keys):
            raise ValueError("DataBatch存在重复证券与时间")
        if any(bar.source != self.source or bar.adjustment_basis != self.adjustment_basis for bar in self.bars):
            raise ValueError("DataBatch来源或复权口径与明细不一致")
        ordered = tuple(sorted(self.bars, key=lambda bar: (bar.timestamp, bar.code)))
        if self.bars != ordered:
            object.__setattr__(self, "bars", ordered)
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

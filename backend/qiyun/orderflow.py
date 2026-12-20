"""逐笔成交订单流统计。只处理逐笔成交(L3/成交回报)；绝不冒充盘口深度(Level-2)。"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence


@dataclass(frozen=True)
class TradeTick:
    timestamp: datetime
    price: float
    volume: int                 # 股数，不是手数
    side: str                   # BUY / SELL / UNKNOWN；必须由可信来源提供
    source: str


@dataclass(frozen=True)
class FlowSnapshot:
    data_type: str
    tick_count: int
    buy_volume: int
    sell_volume: int
    unknown_volume: int
    signed_imbalance: float | None
    large_buy_volume: int
    large_sell_volume: int
    large_trade_threshold_shares: int
    warnings: tuple[str, ...]


def analyze_trade_flow(ticks: Sequence[TradeTick],
                       large_trade_threshold_shares: int = 30_000) -> FlowSnapshot:
    """统计已标注方向的逐笔成交；UNKNOWN 不参与买卖方向推断。

    输入必须按时间升序、带时区，且同一批次应来自一致的成交数据源。
    signed_imbalance=(主动买量-主动卖量)/(主动买量+主动卖量)。
    """
    if large_trade_threshold_shares <= 0:
        raise ValueError("大单阈值必须为正股数")
    if not ticks:
        raise ValueError("逐笔成交数据为空")
    prev = None
    sources = set()
    buy = sell = unknown = large_buy = large_sell = 0
    for t in ticks:
        if t.timestamp.tzinfo is None or t.timestamp.utcoffset() is None:
            raise ValueError("逐笔时间戳必须包含时区")
        stamp = t.timestamp.astimezone(timezone.utc)
        if prev is not None and stamp < prev:
            raise ValueError("逐笔成交时间必须升序")
        prev = stamp
        if t.price <= 0 or t.volume <= 0:
            raise ValueError("成交价格和成交股数必须为正数")
        if not t.source:
            raise ValueError("逐笔数据必须注明来源")
        sources.add(t.source)
        side = t.side.upper()
        if side == "BUY":
            buy += t.volume
            if t.volume >= large_trade_threshold_shares:
                large_buy += t.volume
        elif side == "SELL":
            sell += t.volume
            if t.volume >= large_trade_threshold_shares:
                large_sell += t.volume
        elif side == "UNKNOWN":
            unknown += t.volume
        else:
            raise ValueError("side 只能是 BUY、SELL 或 UNKNOWN")
    if len(sources) > 1:
        raise ValueError("同一订单流窗口不可混用多个数据源")
    signed_total = buy + sell
    imbalance = (buy - sell) / signed_total if signed_total else None
    warnings = []
    if unknown:
        warnings.append("存在方向未知成交；未将其猜测为主动买入或卖出")
    if signed_total == 0:
        warnings.append("没有可确认方向的成交，订单流方向不可用")
    warnings.append("数据类型为逐笔成交统计，不包含完整盘口挂单深度，不属于真实Level-2盘口")
    return FlowSnapshot("L3_TRADE_TAPE", len(ticks), buy, sell, unknown,
                        round(imbalance, 6) if imbalance is not None else None,
                        large_buy, large_sell, large_trade_threshold_shares,
                        tuple(warnings))

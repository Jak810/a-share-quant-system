"""Call-auction execution adapter for research backtests.

Daily OHLC opens are never treated as auction fills. Candidate-grade auction
execution requires per-order allocation evidence for every attempted order.
This module does not connect to a broker or invent unmatched volume.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Mapping, Sequence

from .auction import (
    AuctionAllocation,
    AuctionExecution,
    AuctionObservation,
    AuctionOrder,
    AuctionPhase,
    AuctionStatus,
    Exchange,
    SessionSpec,
    execute_auction_orders,
)
from .ledger import Side

CHINA_TZ = timezone(timedelta(hours=8))
SIMPLIFIED_DAILY_OPEN = "simplified_daily_open"
CALL_AUCTION_EVIDENCE = "call_auction_evidence"


@dataclass(frozen=True)
class AuctionFillEvidence:
    """Point-in-time per-order auction allocation bound to one session."""
    order_id: str
    session_date: date
    observation: AuctionObservation
    allocation: AuctionAllocation
    exchange: Exchange
    limit_price: float
    submitted_at: datetime
    phase: AuctionPhase = AuctionPhase.OPENING

    def __post_init__(self) -> None:
        if not isinstance(self.order_id, str) or not self.order_id.strip():
            raise ValueError("竞价证据必须包含订单标识")
        if type(self.session_date) is not date:
            raise ValueError("竞价证据交易日必须为date")
        if not isinstance(self.observation, AuctionObservation):
            raise TypeError("observation必须为AuctionObservation")
        if not isinstance(self.allocation, AuctionAllocation):
            raise TypeError("allocation必须为AuctionAllocation")
        if not isinstance(self.exchange, Exchange):
            raise TypeError("exchange必须为Exchange")
        if not isinstance(self.phase, AuctionPhase):
            raise TypeError("phase必须为AuctionPhase")
        if (isinstance(self.limit_price, bool) or not isinstance(self.limit_price, (int, float))
                or not isfinite(self.limit_price) or self.limit_price <= 0):
            raise ValueError("竞价限价必须为有限正数")
        if (not isinstance(self.submitted_at, datetime) or self.submitted_at.tzinfo is None
                or self.submitted_at.utcoffset() is None
                or self.submitted_at.utcoffset().total_seconds() != 8 * 60 * 60):
            raise ValueError("竞价实际申报时间必须带UTC+8时区")
        if self.submitted_at.date() != self.session_date:
            raise ValueError("竞价实际申报日期与交易日不一致")
        if self.submitted_at > self.observation.uncrossed_at:
            raise ValueError("竞价实际申报时间不得晚于撮合时间")
        if self.allocation.order_id != self.order_id:
            raise ValueError("分配证据订单标识与竞价证据不一致")
        if self.observation.session_date != self.session_date:
            raise ValueError("竞价观察交易日与证据交易日不一致")
        if self.observation.exchange is not self.exchange:
            raise ValueError("竞价观察交易所与证据不一致")
        if self.observation.phase is not self.phase:
            raise ValueError("竞价观察阶段与证据不一致")


def china_signal_time(signal_at: datetime) -> datetime:
    if signal_at.tzinfo is None or signal_at.utcoffset() is None:
        raise ValueError("信号时间必须带时区")
    return signal_at.astimezone(CHINA_TZ)


def resolve_auction_fill(
    *,
    order_id: str,
    code: str,
    side: Side,
    quantity: int,
    signal_at: datetime,
    session_date: date,
    evidence: AuctionFillEvidence,
    spec: SessionSpec,
) -> AuctionExecution:
    """Resolve one backtest order exclusively from supplied auction evidence."""
    if evidence.order_id != order_id:
        raise ValueError("竞价证据与回测订单标识不一致")
    if evidence.session_date != session_date:
        raise ValueError("竞价证据交易日与回测执行日不一致")
    if not isinstance(spec, SessionSpec):
        raise TypeError("集合竞价必须提供显式SessionSpec")
    session_spec = spec
    auction_order = AuctionOrder(
        order_id=order_id,
        code=code,
        exchange=evidence.exchange,
        phase=evidence.phase,
        side="buy" if side == Side.BUY else "sell",
        quantity=quantity,
        limit_price=float(evidence.limit_price),
        signal_at=china_signal_time(signal_at),
        submitted_at=evidence.submitted_at,
        session_date=session_date,
    )
    results = execute_auction_orders(
        (auction_order,), evidence.observation, (evidence.allocation,), session_spec,
    )
    return results[0]


def index_auction_evidence(
    records: Sequence[AuctionFillEvidence] | Mapping[tuple[str, date], AuctionFillEvidence] | None,
) -> dict[tuple[str, date], AuctionFillEvidence]:
    if records is None:
        return {}
    if isinstance(records, Mapping):
        indexed = {}
        for key, value in records.items():
            if (not isinstance(key, tuple) or len(key) != 2
                    or not isinstance(value, AuctionFillEvidence)):
                raise TypeError("竞价证据映射必须使用(order_id, session_date)键")
            if key != (value.order_id, value.session_date):
                raise ValueError("竞价证据映射键与证据内容不一致")
            indexed[key] = value
        return indexed
    if isinstance(records, (str, bytes)) or not isinstance(records, Sequence):
        raise TypeError("竞价证据必须为AuctionFillEvidence序列或映射")
    indexed = {}
    for item in records:
        if not isinstance(item, AuctionFillEvidence):
            raise TypeError("竞价证据必须为AuctionFillEvidence")
        key = (item.order_id, item.session_date)
        if key in indexed:
            raise ValueError("同一订单同一交易日存在重复竞价证据")
        indexed[key] = item
    return indexed


def require_auction_evidence(
    indexed: Mapping[tuple[str, date], AuctionFillEvidence],
    order_id: str,
    session_date: date,
) -> AuctionFillEvidence:
    evidence = indexed.get((order_id, session_date))
    if evidence is None:
        raise ValueError(
            f"集合竞价模式缺少订单{order_id}在{session_date.isoformat()}的逐单分配证据，拒绝用日线开盘价猜测成交"
        )
    return evidence


def auction_fill_is_complete(execution: AuctionExecution, quantity: int) -> bool:
    return execution.status is AuctionStatus.FILLED and execution.filled_quantity == quantity

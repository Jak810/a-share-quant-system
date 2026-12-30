"""Microstructure research on explicit auction, book, tape and volume evidence.

Level-2 and tick feeds are not available in this repository. Algorithms run
only when the caller supplies the matching contract. Daily closes cannot stand
in for book, tape or auction evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from .algorithm_library import (
    OrderBookSnapshot, liquidity_capacity, order_book_imbalance,
    order_flow_imbalance, volume_distribution,
)
from .market_rules import classify_ashare_session
from .orderflow import TradeTick


L2_FEED_STATUS = "blocked_on_data"
TICK_FEED_STATUS = "blocked_on_data"


@dataclass(frozen=True)
class AuctionPrint:
    code: str
    timestamp: datetime
    indicative_price: float
    matched_volume: float
    unmatched_buy: float
    unmatched_sell: float
    source: str

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("竞价时间必须带时区")
        if min(self.indicative_price, self.matched_volume) <= 0:
            raise ValueError("竞价指示价和匹配量必须为正")
        if min(self.unmatched_buy, self.unmatched_sell) < 0:
            raise ValueError("未匹配量不能为负")
        if not self.source.strip():
            raise ValueError("竞价证据必须注明来源")
        phase = classify_ashare_session(self.timestamp.hour, self.timestamp.minute)
        if phase not in {"opening_auction", "closing_auction", "auction_freeze"}:
            raise ValueError("竞价打印必须落在开盘或收盘竞价时段")


@dataclass(frozen=True)
class MicrostructureReport:
    code: str
    opening_auction_imbalance: float | None
    order_book_imbalance: float | None
    order_flow_imbalance: float | None
    liquidity_capacity: float | None
    volume_distribution: tuple[float, ...] | None
    blocked: tuple[str, ...]
    live_permission: bool = False


class Level2FeedAdapter:
    status = L2_FEED_STATUS

    def fetch_book(self, code: str) -> OrderBookSnapshot:
        raise PermissionError("Level-2盘口feed未接入，禁止用日线或快照猜测买卖档")

    def fetch_ticks(self, code: str) -> tuple[TradeTick, ...]:
        raise PermissionError("逐笔成交通feed未接入，禁止伪造方向成交")


def auction_imbalance(prints: Sequence[AuctionPrint] | None) -> float:
    if not prints:
        raise ValueError("开盘竞价研究需要竞价打印合同")
    last = prints[-1]
    total = last.unmatched_buy + last.unmatched_sell
    if total <= 0 and last.matched_volume <= 0:
        raise ValueError("竞价量必须为正")
    denom = last.unmatched_buy + last.unmatched_sell + last.matched_volume
    return (last.unmatched_buy - last.unmatched_sell) / denom


def research_microstructure(
    code: str,
    *,
    auction_prints: Sequence[AuctionPrint] | None = None,
    book: OrderBookSnapshot | None = None,
    ticks: Sequence[TradeTick] | None = None,
    amount: float | None = None,
    volumes: Sequence[float] | None = None,
) -> MicrostructureReport:
    blocked = []
    auction = book_imb = flow = liq = dist = None
    try:
        auction = auction_imbalance(auction_prints)
    except ValueError:
        blocked.append("opening_auction:blocked_on_data")
    try:
        book_imb = order_book_imbalance(book)
    except ValueError:
        blocked.append("order_book:blocked_on_data")
    try:
        flow = order_flow_imbalance(ticks)
    except ValueError:
        blocked.append("order_flow:blocked_on_data")
    try:
        if amount is None:
            raise ValueError("missing amount")
        liq = liquidity_capacity(amount)
    except ValueError:
        blocked.append("liquidity:blocked_on_data")
    try:
        dist = volume_distribution(volumes)
    except ValueError:
        blocked.append("volume_distribution:blocked_on_data")
    return MicrostructureReport(code, auction, book_imb, flow, liq, dist, tuple(blocked), False)

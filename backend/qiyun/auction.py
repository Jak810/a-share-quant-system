"""Point-in-time call-auction contracts for research/simulation only.

This module deliberately does not infer an individual order's fill from daily OHLC
or aggregate auction volume. Candidate-grade fills require provider-supplied,
order-level allocation evidence tied to a point-in-time auction observation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from enum import Enum
from math import isfinite


def _require_china_time(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label}必须带时区")
    if value.utcoffset().total_seconds() != 8 * 60 * 60:
        raise ValueError(f"{label}必须使用中国标准时间UTC+8")


class Exchange(str, Enum):
    SSE = "SSE"
    SZSE = "SZSE"
    BSE = "BSE"


class AuctionPhase(str, Enum):
    OPENING = "opening_auction"
    CLOSING = "closing_auction"


class AuctionStatus(str, Enum):
    FILLED = "filled"
    PARTIAL = "partial"
    NO_MATCH = "no_match"
    NOT_ALLOCATED = "not_allocated"
    BLOCKED_LIMIT_QUEUE = "blocked_limit_queue"


@dataclass(frozen=True)
class SessionSpec:
    """Versioned exchange session rules; times are China Standard Time."""
    exchange: Exchange
    version: str
    effective_from: date
    effective_to: date | None
    opening_start: time = time(9, 15)
    opening_cancel_freeze: time = time(9, 20)
    opening_cutoff: time = time(9, 25)
    continuous_morning_start: time = time(9, 30)
    continuous_morning_end: time = time(11, 30)
    continuous_afternoon_start: time = time(13, 0)
    closing_start: time = time(14, 57)
    closing_cutoff: time = time(15, 0)

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("交易时段规则版本不能为空")
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("规则有效期必须为左闭右开且结束晚于开始")
        ordered = (
            self.opening_start, self.opening_cancel_freeze, self.opening_cutoff,
            self.continuous_morning_start, self.continuous_morning_end,
            self.continuous_afternoon_start, self.closing_start, self.closing_cutoff,
        )
        if tuple(sorted(ordered)) != ordered:
            raise ValueError("交易时段边界必须严格按时间递增")

    def applies_on(self, session_date: date) -> bool:
        return self.effective_from <= session_date and (
            self.effective_to is None or session_date < self.effective_to
        )

    def cancel_allowed(self, phase: AuctionPhase, at: time) -> bool:
        if phase is AuctionPhase.OPENING:
            return self.opening_start <= at < self.opening_cancel_freeze
        return False  # closing-auction orders are non-cancellable in this session spec


def standard_cn_session_spec(
    exchange: Exchange, *, version: str, effective_from: date,
    effective_to: date | None = None,
) -> SessionSpec:
    """Construct the published standard session template, not a holiday calendar."""
    return SessionSpec(exchange, version, effective_from, effective_to)


@dataclass(frozen=True)
class AuctionOrder:
    order_id: str
    code: str
    exchange: Exchange
    phase: AuctionPhase
    side: str
    quantity: int
    limit_price: float
    signal_at: datetime
    submitted_at: datetime
    session_date: date

    def __post_init__(self) -> None:
        if not self.order_id.strip() or not self.code.strip():
            raise ValueError("订单标识和证券代码不能为空")
        if self.side not in {"buy", "sell"}:
            raise ValueError("订单方向必须为buy或sell")
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int) or self.quantity <= 0:
            raise ValueError("订单数量必须为正整数")
        if not isfinite(self.limit_price) or self.limit_price <= 0:
            raise ValueError("限价必须为有限正数")
        _require_china_time(self.signal_at, "信号时间")
        _require_china_time(self.submitted_at, "申报时间")
        if self.signal_at > self.submitted_at:
            raise ValueError("订单信号时间不得晚于申报时间")
        if self.signal_at.date() > self.session_date:
            raise ValueError("信号日期不得晚于竞价交易日")


@dataclass(frozen=True)
class AuctionObservation:
    exchange: Exchange
    phase: AuctionPhase
    session_date: date
    uncrossed_at: datetime
    observed_at: datetime
    source: str
    clearing_price: float | None
    matched_volume: int
    limit_up_queue: bool = False
    limit_down_queue: bool = False

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("竞价数据来源不能为空")
        _require_china_time(self.uncrossed_at, "撮合时间")
        _require_china_time(self.observed_at, "竞价观察时间")
        if self.observed_at < self.uncrossed_at:
            raise ValueError("竞价结果观察时间不得早于撮合时间")
        if isinstance(self.matched_volume, bool) or not isinstance(self.matched_volume, int) or self.matched_volume < 0:
            raise ValueError("竞价撮合量必须为非负整数")
        if self.matched_volume == 0:
            if self.clearing_price is not None:
                raise ValueError("无撮合量时不得提供成交价")
        elif self.clearing_price is None or not isfinite(self.clearing_price) or self.clearing_price <= 0:
            raise ValueError("有撮合量时必须提供有限正数撮合价")
        if self.limit_up_queue and self.limit_down_queue:
            raise ValueError("同一竞价结果不能同时处于涨停和跌停队列")


@dataclass(frozen=True)
class AuctionAllocation:
    """Provider-supplied per-order allocation; zero quantity is explicit non-allocation."""
    order_id: str
    filled_quantity: int
    fill_price: float | None
    source: str
    observed_at: datetime

    def __post_init__(self) -> None:
        if not self.order_id.strip() or not self.source.strip():
            raise ValueError("分配证据必须包含订单标识和来源")
        if isinstance(self.filled_quantity, bool) or not isinstance(self.filled_quantity, int) or self.filled_quantity < 0:
            raise ValueError("分配数量必须为非负整数")
        _require_china_time(self.observed_at, "分配证据时间")
        if self.filled_quantity == 0:
            if self.fill_price is not None:
                raise ValueError("零成交分配不得包含成交价")
        elif self.fill_price is None or not isfinite(self.fill_price) or self.fill_price <= 0:
            raise ValueError("正成交分配必须包含有限正数成交价")


@dataclass(frozen=True)
class AuctionExecution:
    order_id: str
    status: AuctionStatus
    filled_quantity: int
    fill_price: float | None
    reason_code: str
    execution_phase: AuctionPhase
    execution_source: str


def execute_auction_orders(
    orders: tuple[AuctionOrder, ...],
    observation: AuctionObservation,
    allocation_evidence: tuple[AuctionAllocation, ...],
    spec: SessionSpec,
) -> tuple[AuctionExecution, ...]:
    """Resolve fills only from explicit point-in-time order-level allocation evidence."""
    if not spec.applies_on(observation.session_date):
        raise ValueError("竞价交易日不在交易时段规则有效期内")
    if observation.exchange is not spec.exchange:
        raise ValueError("交易所与交易时段规则不匹配")
    if observation.uncrossed_at.date() != observation.session_date:
        raise ValueError("撮合时间与交易日不一致")
    if observation.phase is AuctionPhase.OPENING:
        if observation.uncrossed_at.time() != spec.opening_cutoff:
            raise ValueError("开盘竞价撮合时间与规则不一致")
    elif observation.uncrossed_at.time() != spec.closing_cutoff:
        raise ValueError("收盘竞价撮合时间与规则不一致")

    order_ids = [order.order_id for order in orders]
    if len(order_ids) != len(set(order_ids)):
        raise ValueError("订单标识不得重复")
    evidence_ids = [item.order_id for item in allocation_evidence]
    if len(evidence_ids) != len(set(evidence_ids)):
        raise ValueError("订单分配证据不得重复")
    if set(order_ids) != set(evidence_ids):
        raise ValueError("每笔订单必须有明确的成交或零成交分配证据")

    evidence_by_id = {item.order_id: item for item in allocation_evidence}
    total_filled = 0
    results: list[AuctionExecution] = []
    for order in orders:
        if order.exchange is not observation.exchange or order.phase is not observation.phase:
            raise ValueError("订单与竞价观察的交易所或阶段不匹配")
        if order.session_date != observation.session_date:
            raise ValueError("订单与竞价观察的交易日不匹配")
        if order.submitted_at.date() != order.session_date:
            raise ValueError("竞价订单必须在对应交易日申报")
        if order.signal_at >= observation.uncrossed_at:
            raise ValueError("竞价信号不得使用撮合结果或撮合后的信息")
        submit_time = order.submitted_at.time()
        if order.phase is AuctionPhase.OPENING:
            if not (spec.opening_start <= submit_time < spec.opening_cutoff):
                raise ValueError("订单申报时间不在开盘竞价申报窗口")
        elif not (spec.closing_start <= submit_time < spec.closing_cutoff):
            raise ValueError("订单申报时间不在收盘竞价申报窗口")

        allocation = evidence_by_id[order.order_id]
        if allocation.observed_at < observation.uncrossed_at:
            raise ValueError("成交分配证据不得早于竞价撮合")
        if allocation.filled_quantity > order.quantity:
            raise ValueError("成交数量不得超过订单数量")
        if allocation.filled_quantity and observation.matched_volume == 0:
            raise ValueError("无竞价撮合量时不得分配成交")
        if allocation.filled_quantity and allocation.fill_price != observation.clearing_price:
            raise ValueError("订单成交价必须与竞价撮合价一致")
        if allocation.filled_quantity and order.side == "buy" and order.limit_price < allocation.fill_price:
            raise ValueError("买入限价低于竞价成交价")
        if allocation.filled_quantity and order.side == "sell" and order.limit_price > allocation.fill_price:
            raise ValueError("卖出限价高于竞价成交价")

        blocked = (
            (order.side == "buy" and observation.limit_up_queue)
            or (order.side == "sell" and observation.limit_down_queue)
        )
        if blocked and allocation.filled_quantity:
            raise ValueError("涨跌停队列阻断时不能记录成交")
        total_filled += allocation.filled_quantity
        if blocked:
            status, reason = AuctionStatus.BLOCKED_LIMIT_QUEUE, "limit_queue_blocked"
        elif observation.matched_volume == 0:
            status, reason = AuctionStatus.NO_MATCH, "auction_no_match"
        elif allocation.filled_quantity == 0:
            status, reason = AuctionStatus.NOT_ALLOCATED, "auction_order_not_allocated"
        elif allocation.filled_quantity < order.quantity:
            status, reason = AuctionStatus.PARTIAL, "auction_partial_fill"
        else:
            status, reason = AuctionStatus.FILLED, "auction_filled"
        results.append(AuctionExecution(
            order.order_id, status, allocation.filled_quantity,
            allocation.fill_price, reason, observation.phase, allocation.source,
        ))
    if total_filled > observation.matched_volume:
        raise ValueError("订单分配总成交量超过竞价总撮合量")
    return tuple(results)



def apply_auction_executions(
    orders: tuple[AuctionOrder, ...],
    executions: tuple[AuctionExecution, ...],
    observation: AuctionObservation,
    *,
    ledger,
    fee_calculator,
) -> tuple:
    """Atomically apply confirmed auction fills to the paper ledger.

    The caller must first obtain executions from execute_auction_orders using
    point-in-time, order-level allocation evidence. Zero-fill outcomes are
    retained by the caller as execution records and do not mutate the ledger.
    A failed fill rejects the whole batch: cash, lots, realized P&L and applied
    trade IDs remain unchanged.
    """
    from copy import deepcopy
    from .ledger import Fill, PaperLedger, Side

    if not isinstance(ledger, PaperLedger):
        raise ValueError("ledger必须为PaperLedger")
    if not callable(fee_calculator):
        raise ValueError("fee_calculator必须可调用")
    order_ids = [item.order_id for item in orders]
    execution_ids = [item.order_id for item in executions]
    if len(order_ids) != len(set(order_ids)) or set(order_ids) != set(execution_ids):
        raise ValueError("竞价执行结果必须与订单ID一一对应")
    if len(execution_ids) != len(set(execution_ids)):
        raise ValueError("竞价执行结果存在重复订单ID")

    by_order = {item.order_id: item for item in orders}
    staged = deepcopy(ledger)
    fills = []
    for result in executions:
        order = by_order[result.order_id]
        if (result.execution_phase is not order.phase
                or observation.phase is not order.phase
                or observation.session_date != order.session_date
                or observation.exchange is not order.exchange):
            raise ValueError("竞价执行阶段或撮合观察与订单不一致")
        if result.filled_quantity < 0 or result.filled_quantity > order.quantity:
            raise ValueError("竞价成交数量超出订单范围")
        if not result.execution_source.strip() or not result.reason_code.strip():
            raise ValueError("竞价执行结果必须包含来源和原因码")
        if result.filled_quantity == 0:
            if result.fill_price is not None:
                raise ValueError("零成交结果不得包含成交价")
            if result.status not in {
                AuctionStatus.NO_MATCH, AuctionStatus.NOT_ALLOCATED,
                AuctionStatus.BLOCKED_LIMIT_QUEUE,
            }:
                raise ValueError("零成交数量与竞价执行状态不一致")
            continue
        if result.status is AuctionStatus.FILLED and result.filled_quantity != order.quantity:
            raise ValueError("全额成交状态的数量必须等于订单数量")
        if result.status is AuctionStatus.PARTIAL and not 0 < result.filled_quantity < order.quantity:
            raise ValueError("部分成交状态的数量必须小于订单数量且大于零")
        if result.status not in {AuctionStatus.FILLED, AuctionStatus.PARTIAL}:
            raise ValueError("非成交状态不得应用到资金持仓账本")
        if result.fill_price is None or not isfinite(result.fill_price) or result.fill_price <= 0:
            raise ValueError("竞价成交价格无效")
        side = Side.BUY if order.side == "buy" else Side.SELL
        fees = fee_calculator(side, result.filled_quantity, result.fill_price)
        trade_id = f"auction:{order.session_date.isoformat()}:{order.phase.value}:{order.order_id}"
        fill = Fill(
            trade_id, order.code, side, result.filled_quantity,
            result.fill_price, fees, observation.uncrossed_at,
            f"auction:{order.phase.value}:{result.execution_source}",
        )
        staged.apply(fill)
        fills.append(fill)

    object.__setattr__(ledger, "__dict__", staged.__dict__)
    return tuple(fills)

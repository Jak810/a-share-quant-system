"""Deterministic paper-trading ledger with explicit fees and T+1 sellability.

This is an internal accounting engine. It does not connect to a broker and does
not infer fees, fills, corporate actions, or settlement rules from incomplete data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from math import isfinite
from numbers import Integral, Real
from typing import Mapping

from .models import MAX_ORDER_SHARES

def _finite_number(value: object) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True)
class Fill:
    trade_id: str
    code: str
    side: Side
    quantity: int
    price: float
    fees: float
    executed_at: datetime
    source: str

    def __post_init__(self) -> None:
        if (not isinstance(self.trade_id, str) or not self.trade_id.strip()
                or not isinstance(self.code, str) or not self.code.strip()
                or not isinstance(self.source, str) or not self.source.strip()):
            raise ValueError("trade_id、code、source 不能为空")
        if (isinstance(self.quantity, bool) or not isinstance(self.quantity, Integral)
                or not 0 < self.quantity <= MAX_ORDER_SHARES
                or not _finite_number(self.price) or float(self.price) <= 0
                or not _finite_number(self.fees) or float(self.fees) < 0):
            raise ValueError("成交数量/价格必须为正，费用不得为负")
        if (not isinstance(self.side, Side)
                or not isinstance(self.executed_at, datetime)
                or self.executed_at.tzinfo is None or self.executed_at.utcoffset() is None):
            raise ValueError("成交时间必须带时区")
        if self.side == Side.BUY and self.quantity % 100:
            raise ValueError("普通A股买入须为100股整数倍")
        object.__setattr__(self, "quantity", int(self.quantity))
        object.__setattr__(self, "price", float(self.price))
        object.__setattr__(self, "fees", float(self.fees))


@dataclass
class Lot:
    code: str
    quantity: int
    unit_cost: float  # includes allocated buy-side fees
    bought_on: date

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("持仓批次证券代码不能为空")
        if (isinstance(self.quantity, bool) or not isinstance(self.quantity, Integral)
                or not 1 <= self.quantity <= MAX_ORDER_SHARES):
            raise ValueError("持仓批次数量必须为支持范围内的正整数")
        if not _finite_number(self.unit_cost) or float(self.unit_cost) <= 0:
            raise ValueError("持仓批次成本必须为有限正数")
        if not isinstance(self.bought_on, date):
            raise ValueError("持仓批次买入日期无效")
        self.quantity = int(self.quantity)
        self.unit_cost = float(self.unit_cost)


@dataclass(frozen=True)
class LedgerSnapshot:
    cash: float
    market_value: float
    total_asset: float
    realized_pnl: float
    unrealized_pnl: float
    positions: dict[str, int]


@dataclass
class PaperLedger:
    initial_cash: float
    cash: float = field(init=False)
    lots: list[Lot] = field(default_factory=list)
    applied_trade_ids: set[str] = field(default_factory=set)
    realized_pnl: float = 0.0
    fills: list[Fill] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not _finite_number(self.initial_cash) or float(self.initial_cash) <= 0:
            raise ValueError("初始现金必须为正数")
        self.cash = float(self.initial_cash)
        self.initial_cash = self.cash

    def quantity(self, code: str) -> int:
        return sum(lot.quantity for lot in self.lots if lot.code == code)

    def sellable_quantity(self, code: str, on_date: date) -> int:
        # A-share T+1: lots bought today cannot be sold today.
        return sum(lot.quantity for lot in self.lots if lot.code == code and lot.bought_on < on_date)

    def apply(self, fill: Fill) -> float:
        """Apply a confirmed paper fill; return realized P&L from this fill."""
        if not isinstance(fill, Fill):
            raise ValueError("成交记录类型无效")
        if (not _finite_number(self.cash) or self.cash < 0
                or not _finite_number(self.realized_pnl)):
            raise ValueError("账本现金或已实现损益无效，拒绝记账")
        if not isinstance(self.lots, list) or any(
            not isinstance(lot, Lot)
            or not isinstance(lot.code, str) or not lot.code.strip()
            or isinstance(lot.quantity, bool) or not isinstance(lot.quantity, Integral)
            or not 1 <= lot.quantity <= MAX_ORDER_SHARES
            or not _finite_number(lot.unit_cost) or lot.unit_cost <= 0
            or not isinstance(lot.bought_on, date)
            for lot in self.lots
        ):
            raise ValueError("账本持仓批次无效，拒绝记账")
        if (not isinstance(self.applied_trade_ids, set)
                or any(not isinstance(trade_id, str) for trade_id in self.applied_trade_ids)
                or not isinstance(self.fills, list)
                or any(not isinstance(applied_fill, Fill) for applied_fill in self.fills)):
            raise ValueError("账本成交状态无效，拒绝记账")
        fill_ids = [applied_fill.trade_id for applied_fill in self.fills]
        if len(fill_ids) != len(set(fill_ids)) or set(fill_ids) != self.applied_trade_ids:
            raise ValueError("账本成交记录与成交ID状态不一致，拒绝记账")
        if fill.trade_id in self.applied_trade_ids:
            raise ValueError("重复成交 trade_id，拒绝重复记账")
        cash = float(self.cash)
        realized_balance = float(self.realized_pnl)
        if not isinstance(fill.side, Side):
            raise ValueError("不支持的成交方向")
        trade_date = fill.executed_at.date()
        try:
            gross = fill.quantity * fill.price
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError("成交金额超出有效范围，拒绝记账") from exc
        if not _finite_number(gross):
            raise ValueError("成交金额超出有效范围，拒绝记账")
        realized = 0.0
        next_realized = realized_balance
        if fill.side == Side.BUY:
            debit = gross + fill.fees
            next_cash = cash - debit
            unit_cost = debit / fill.quantity
            if not all(_finite_number(value) for value in (debit, next_cash, unit_cost)):
                raise ValueError("买入现金或成本计算结果无效，拒绝记账")
            if debit > cash or next_cash < 0:
                raise ValueError("现金不足，拒绝记账")
            new_lots = [*self.lots, Lot(fill.code, fill.quantity, unit_cost, trade_date)]
        elif fill.side == Side.SELL:
            if fill.quantity > self.sellable_quantity(fill.code, trade_date):
                raise ValueError("可卖数量不足或违反T+1，拒绝记账")
            remaining = fill.quantity
            cost = 0.0
            allocations: list[tuple[Lot, int]] = []
            # FIFO allocation is explicit and deterministic.
            for lot in self.lots:
                if lot.code != fill.code or lot.bought_on >= trade_date or remaining == 0:
                    continue
                take = min(lot.quantity, remaining)
                cost += take * lot.unit_cost
                remaining -= take
                allocations.append((lot, take))
            if remaining:
                raise ValueError("内部可卖数量分配不一致")
            proceeds = gross - fill.fees
            if not _finite_number(proceeds) or proceeds < 0:
                raise ValueError("卖出费用不得超过成交金额，拒绝记账")
            realized = proceeds - cost
            next_cash = cash + proceeds
            next_realized = realized_balance + realized
            if not all(_finite_number(value) for value in (cost, realized, next_cash, next_realized)):
                raise ValueError("卖出现金或损益计算结果无效，拒绝记账")
            if next_cash < 0:
                raise ValueError("卖出后现金不得为负数，拒绝记账")
            take_by_lot = {id(lot): take for lot, take in allocations}
            new_lots = []
            for lot in self.lots:
                remaining_quantity = lot.quantity - take_by_lot.get(id(lot), 0)
                if remaining_quantity:
                    new_lots.append(Lot(lot.code, remaining_quantity, lot.unit_cost, lot.bought_on))
        else:
            raise ValueError("不支持的成交方向")
        next_ids = self.applied_trade_ids | {fill.trade_id}
        next_fills = [*self.fills, fill]
        next_state = self.__dict__.copy()
        next_state.update(
            lots=new_lots,
            cash=next_cash,
            realized_pnl=next_realized,
            applied_trade_ids=next_ids,
            fills=next_fills,
        )
        object.__setattr__(self, "__dict__", next_state)
        return realized

    def snapshot(self, marks: dict[str, float]) -> LedgerSnapshot:
        if not isinstance(marks, Mapping):
            raise ValueError("估值标记必须为映射类型")
        if (not _finite_number(self.cash) or float(self.cash) < 0
                or not _finite_number(self.realized_pnl)):
            raise ValueError("账本现金或已实现损益无效")
        if not isinstance(self.lots, list) or any(
            not isinstance(lot, Lot)
            or not isinstance(lot.code, str) or not lot.code.strip()
            or isinstance(lot.quantity, bool) or not isinstance(lot.quantity, Integral)
            or not 1 <= lot.quantity <= MAX_ORDER_SHARES
            or not _finite_number(lot.unit_cost) or lot.unit_cost <= 0
            or not isinstance(lot.bought_on, date)
            for lot in self.lots
        ):
            raise ValueError("账本持仓批次无效")
        cash = float(self.cash)
        realized_balance = float(self.realized_pnl)
        positions = {code: self.quantity(code) for code in sorted({lot.code for lot in self.lots})}
        market_value = 0.0
        unrealized = 0.0
        for code, qty in positions.items():
            if code not in marks or not _finite_number(marks[code]) or float(marks[code]) <= 0:
                raise ValueError(f"缺少有效持仓估值: {code}")
            mark = float(marks[code])
            lots = [lot for lot in self.lots if lot.code == code]
            if any(not _finite_number(lot.unit_cost) or lot.unit_cost <= 0 for lot in lots):
                raise ValueError(f"持仓成本无效: {code}")
            try:
                value = qty * mark
                unrealized_value = sum(
                    lot.quantity * (mark - lot.unit_cost) for lot in lots
                )
            except (OverflowError, TypeError, ValueError) as exc:
                raise ValueError(f"持仓估值计算结果无效: {code}") from exc
            market_value += value
            unrealized += unrealized_value
            if not isfinite(value) or not isfinite(market_value) or not isfinite(unrealized):
                raise ValueError(f"持仓估值计算结果无效: {code}")
        total_asset = cash + market_value
        if not isfinite(total_asset):
            raise ValueError("总资产估值计算结果无效")
        return LedgerSnapshot(cash, market_value, total_asset,
                              realized_balance, unrealized, positions)

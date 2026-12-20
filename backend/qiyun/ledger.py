"""Deterministic paper-trading ledger with explicit fees and T+1 sellability.

This is an internal accounting engine. It does not connect to a broker and does
not infer fees, fills, corporate actions, or settlement rules from incomplete data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from math import isfinite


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
        if not self.trade_id.strip() or not self.code.strip() or not self.source.strip():
            raise ValueError("trade_id、code、source 不能为空")
        if (self.quantity <= 0 or not isfinite(float(self.price)) or self.price <= 0
                or not isfinite(float(self.fees)) or self.fees < 0):
            raise ValueError("成交数量/价格必须为正，费用不得为负")
        if self.executed_at.tzinfo is None or self.executed_at.utcoffset() is None:
            raise ValueError("成交时间必须带时区")
        if self.quantity % 100:
            raise ValueError("当前基础账本仅接受100股整数倍成交")


@dataclass
class Lot:
    code: str
    quantity: int
    unit_cost: float  # includes allocated buy-side fees
    bought_on: date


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
        if not isfinite(float(self.initial_cash)) or self.initial_cash <= 0:
            raise ValueError("初始现金必须为正数")
        self.cash = float(self.initial_cash)

    def quantity(self, code: str) -> int:
        return sum(lot.quantity for lot in self.lots if lot.code == code)

    def sellable_quantity(self, code: str, on_date: date) -> int:
        # A-share T+1: lots bought today cannot be sold today.
        return sum(lot.quantity for lot in self.lots if lot.code == code and lot.bought_on < on_date)

    def apply(self, fill: Fill) -> float:
        """Apply a confirmed paper fill; return realized P&L from this fill."""
        if fill.trade_id in self.applied_trade_ids:
            raise ValueError("重复成交 trade_id，拒绝重复记账")
        if not isfinite(self.cash) or not isfinite(self.realized_pnl):
            raise ValueError("账本现金或已实现损益无效，拒绝记账")
        trade_date = fill.executed_at.date()
        gross = fill.quantity * fill.price
        if not isfinite(gross):
            raise ValueError("成交金额超出有效范围，拒绝记账")
        realized = 0.0
        if fill.side == Side.BUY:
            debit = gross + fill.fees
            next_cash = self.cash - debit
            unit_cost = debit / fill.quantity
            if not isfinite(self.cash) or not isfinite(debit) or not isfinite(next_cash) or not isfinite(unit_cost):
                raise ValueError("买入现金或成本计算结果无效，拒绝记账")
            if debit > self.cash + 1e-8:
                raise ValueError("现金不足，拒绝记账")
            self.cash = next_cash
            self.lots.append(Lot(fill.code, fill.quantity, unit_cost, trade_date))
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
            realized = gross - fill.fees - cost
            proceeds = gross - fill.fees
            next_cash = self.cash + proceeds
            next_realized = self.realized_pnl + realized
            if not all(isfinite(value) for value in (cost, realized, proceeds, next_cash, next_realized)):
                raise ValueError("卖出现金或损益计算结果无效，拒绝记账")
            for lot, take in allocations:
                lot.quantity -= take
                if lot.quantity == 0:
                    self.lots.remove(lot)
            self.cash = next_cash
            self.realized_pnl = next_realized
        else:
            raise ValueError("不支持的成交方向")
        self.applied_trade_ids.add(fill.trade_id)
        self.fills.append(fill)
        return realized

    def snapshot(self, marks: dict[str, float]) -> LedgerSnapshot:
        if not isfinite(self.cash) or not isfinite(self.realized_pnl):
            raise ValueError("账本现金或已实现损益无效")
        positions = {code: self.quantity(code) for code in sorted({lot.code for lot in self.lots})}
        market_value = 0.0
        unrealized = 0.0
        for code, qty in positions.items():
            if (code not in marks or not isfinite(float(marks[code]))
                    or marks[code] <= 0):
                raise ValueError(f"缺少有效持仓估值: {code}")
            value = qty * marks[code]
            market_value += value
            unrealized += sum(lot.quantity * (marks[code] - lot.unit_cost) for lot in self.lots if lot.code == code)
            if not isfinite(value) or not isfinite(market_value) or not isfinite(unrealized):
                raise ValueError(f"持仓估值计算结果无效: {code}")
        total_asset = self.cash + market_value
        if not isfinite(total_asset):
            raise ValueError("总资产估值计算结果无效")
        return LedgerSnapshot(self.cash, market_value, total_asset,
                              self.realized_pnl, unrealized, positions)

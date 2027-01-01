"""Local simulated broker and market-data feed for paper trading only.

No real broker credentials are accepted or stored. This adapter produces
acknowledgements, fills, rejects and fault injections for reconciliation tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Mapping


FORBIDDEN_CREDENTIAL_KEYS = {
    "broker_password", "broker_token", "api_secret", "real_account",
    "trade_password", "production_key",
}


@dataclass(frozen=True)
class SimulatedQuote:
    code: str
    price: Decimal
    as_of: datetime
    source: str
    suspended: bool = False
    limit_up: bool = False
    limit_down: bool = False


@dataclass
class SimulatedOrder:
    order_id: str
    code: str
    side: str
    quantity: int
    status: str
    filled_quantity: int = 0
    avg_price: Decimal | None = None
    reason: str = ""


@dataclass
class SimulatedBroker:
    cash: Decimal
    positions: dict[str, int] = field(default_factory=dict)
    sellable: dict[str, int] = field(default_factory=dict)
    orders: dict[str, SimulatedOrder] = field(default_factory=dict)
    acks: list[dict] = field(default_factory=list)
    fault: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.cash, Decimal) or self.cash < 0:
            raise ValueError("模拟现金必须为非负Decimal")

    @staticmethod
    def reject_real_credentials(config: Mapping | None) -> None:
        if not config:
            return
        lowered = {str(key).lower() for key in config}
        if lowered & FORBIDDEN_CREDENTIAL_KEYS:
            raise PermissionError("模拟券商拒绝真实交易凭证")

    def submit(self, *, order_id: str, code: str, side: str, quantity: int,
               quote: SimulatedQuote, submitted_at: datetime) -> SimulatedOrder:
        if submitted_at.tzinfo is None:
            raise ValueError("申报时间必须带时区")
        if order_id in self.orders:
            raise ValueError("重复订单标识")
        if self.fault == "disconnect":
            order = SimulatedOrder(order_id, code, side, quantity, "UNKNOWN", reason="simulated_disconnect")
            self.orders[order_id] = order
            self.acks.append({"order_id": order_id, "status": "UNKNOWN", "at": submitted_at.isoformat()})
            return order
        if quote.suspended or (side == "buy" and quote.limit_up) or (side == "sell" and quote.limit_down):
            order = SimulatedOrder(order_id, code, side, quantity, "REJECTED", reason="market_blocked")
            self.orders[order_id] = order
            self.acks.append({"order_id": order_id, "status": "REJECTED", "at": submitted_at.isoformat()})
            return order
        if self.fault == "reject":
            order = SimulatedOrder(order_id, code, side, quantity, "REJECTED", reason="injected_reject")
            self.orders[order_id] = order
            self.acks.append({"order_id": order_id, "status": "REJECTED", "at": submitted_at.isoformat()})
            return order
        fill_qty = quantity
        if self.fault == "partial":
            # Preserve A-share 100-share lots for larger simulated orders.
            # Keep the tiny 100-share fault-injection case useful for unit tests.
            fill_qty = quantity // 2 if quantity < 200 else max(100, (quantity // 200) * 100)
        if side == "buy":
            cost = quote.price * fill_qty
            if cost > self.cash:
                order = SimulatedOrder(order_id, code, side, quantity, "REJECTED", reason="insufficient_cash")
                self.orders[order_id] = order
                self.acks.append({"order_id": order_id, "status": "REJECTED", "at": submitted_at.isoformat()})
                return order
            self.cash -= cost
            self.positions[code] = self.positions.get(code, 0) + fill_qty
        elif side == "sell":
            available = self.sellable.get(code, 0)
            if fill_qty > available:
                order = SimulatedOrder(order_id, code, side, quantity, "REJECTED", reason="t_plus_one_or_position")
                self.orders[order_id] = order
                self.acks.append({"order_id": order_id, "status": "REJECTED", "at": submitted_at.isoformat()})
                return order
            self.cash += quote.price * fill_qty
            self.positions[code] = self.positions.get(code, 0) - fill_qty
            self.sellable[code] = available - fill_qty
        else:
            raise ValueError("side必须为buy或sell")
        status = "FILLED" if fill_qty == quantity else ("PARTIAL" if fill_qty else "REJECTED")
        order = SimulatedOrder(order_id, code, side, quantity, status, fill_qty, quote.price, "simulated_fill")
        self.orders[order_id] = order
        self.acks.append({"order_id": order_id, "status": status, "filled": fill_qty,
                          "at": submitted_at.astimezone(timezone.utc).isoformat()})
        return order

    def snapshot(self) -> dict:
        return {
            "cash": str(self.cash),
            "positions": dict(self.positions),
            "sellable": dict(self.sellable),
            "orders": {key: value.status for key, value in self.orders.items()},
        }

    def reconcile(self, local_cash: Decimal, local_positions: Mapping[str, int]) -> dict:
        mismatches = []
        if local_cash != self.cash:
            mismatches.append("cash")
        codes = set(local_positions) | set(self.positions)
        for code in sorted(codes):
            if int(local_positions.get(code, 0)) != int(self.positions.get(code, 0)):
                mismatches.append(f"position:{code}")
        return {"matched": not mismatches, "mismatches": tuple(mismatches), "broker": self.snapshot()}


class SimulatedMarketFeed:
    def __init__(self, quotes: Mapping[str, SimulatedQuote]):
        self._quotes = dict(quotes)

    def get(self, code: str) -> SimulatedQuote:
        if code not in self._quotes:
            raise KeyError("模拟行情缺失，拒绝猜测价格")
        return self._quotes[code]

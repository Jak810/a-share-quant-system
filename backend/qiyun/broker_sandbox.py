"""Broker adapter contract and in-process sandbox.

Real sandbox credentials are blocked. The simulated sandbox supports reconnect,
duplicate client ids, late and partial fills, cancellation, and cash/position
reconciliation. It never routes to a real broker.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from .simulated_broker import FORBIDDEN_CREDENTIAL_KEYS, SimulatedBroker, SimulatedQuote


class BrokerAdapter(Protocol):
    def connect(self) -> str: ...
    def disconnect(self) -> None: ...
    def submit(self, *, client_order_id: str, code: str, side: str, quantity: int,
               quote: SimulatedQuote, submitted_at: datetime): ...
    def cancel(self, client_order_id: str, cancelled_at: datetime): ...
    def poll_events(self) -> tuple[dict, ...]: ...
    def snapshot(self) -> dict: ...
    def reconcile(self, local_cash: Decimal, local_positions: dict[str, int]) -> dict: ...


class RealBrokerSandboxAdapter:
    """Credentialed broker sandbox. Unavailable until real credentials exist."""

    status = "blocked_on_credentials"

    def __init__(self, credentials: dict | None = None):
        raise PermissionError("真实券商沙盒凭证未配置，禁止连接或发送订单")


@dataclass
class SandboxEvent:
    kind: str
    client_order_id: str
    at: datetime
    payload: dict


@dataclass
class SimulatedBrokerSandbox:
    cash: Decimal
    positions: dict[str, int] = field(default_factory=dict)
    sellable: dict[str, int] = field(default_factory=dict)
    connected: bool = False
    session_id: str | None = None
    fault: str | None = None
    _broker: SimulatedBroker | None = None
    _orders: dict[str, dict] = field(default_factory=dict)
    _events: list[SandboxEvent] = field(default_factory=list)
    _seen_fills: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self._broker = SimulatedBroker(self.cash, dict(self.positions), dict(self.sellable))

    @staticmethod
    def reject_real_credentials(config: dict | None) -> None:
        SimulatedBroker.reject_real_credentials(config)
        if config and {str(key).lower() for key in config} & FORBIDDEN_CREDENTIAL_KEYS:
            raise PermissionError("模拟沙盒拒绝真实交易凭证")

    def connect(self) -> str:
        self.connected = True
        self.session_id = f"sandbox-{len(self._events) + 1}"
        self._events.append(SandboxEvent("CONNECT", "", datetime.now().astimezone(), {"session": self.session_id}))
        return self.session_id

    def disconnect(self) -> None:
        self.connected = False
        self._events.append(SandboxEvent("DISCONNECT", "", datetime.now().astimezone(), {}))

    def reconnect(self) -> str:
        self.disconnect()
        return self.connect()

    def submit(self, *, client_order_id: str, code: str, side: str, quantity: int,
               quote: SimulatedQuote, submitted_at: datetime):
        if not self.connected:
            raise ConnectionError("沙盒未连接")
        if submitted_at.tzinfo is None:
            raise ValueError("申报时间必须带时区")
        if side not in {"buy", "sell"}:
            raise ValueError("只允许买入或卖出已有多头")
        if client_order_id in self._orders:
            existing = self._orders[client_order_id]
            self._events.append(SandboxEvent("DUPLICATE", client_order_id, submitted_at, existing))
            return existing
        assert self._broker is not None
        self._broker.fault = self.fault
        order = self._broker.submit(
            order_id=client_order_id, code=code, side=side, quantity=quantity,
            quote=quote, submitted_at=submitted_at,
        )
        record = {
            "client_order_id": client_order_id,
            "status": order.status,
            "filled_quantity": order.filled_quantity,
            "quantity": quantity,
            "side": side,
            "code": code,
        }
        self._orders[client_order_id] = record
        self.cash = self._broker.cash
        self.positions = dict(self._broker.positions)
        self.sellable = dict(self._broker.sellable)
        kind = "LATE_UNKNOWN" if order.status == "UNKNOWN" else order.status
        self._events.append(SandboxEvent(kind, client_order_id, submitted_at, record))
        if order.filled_quantity:
            fill_id = f"{client_order_id}:{order.filled_quantity}"
            self._seen_fills.add(fill_id)
        return record

    def acknowledge_late_fill(self, client_order_id: str, filled_quantity: int, price: Decimal,
                              filled_at: datetime) -> dict:
        if client_order_id not in self._orders:
            raise ValueError("未知订单不能确认迟到成交")
        record = self._orders[client_order_id]
        fill_id = f"{client_order_id}:{filled_quantity}:late"
        if fill_id in self._seen_fills:
            self._events.append(SandboxEvent("DUPLICATE_FILL", client_order_id, filled_at, record))
            return record
        if record["status"] not in {"UNKNOWN", "PARTIAL", "ACK"}:
            raise ValueError("当前状态不能接受迟到成交")
        if filled_quantity <= 0 or filled_quantity > record["quantity"]:
            raise ValueError("迟到成交数量无效")
        assert self._broker is not None
        if record["side"] == "buy":
            cost = price * filled_quantity
            if cost > self._broker.cash:
                raise ValueError("迟到买入成交现金不足")
            self._broker.cash -= cost
            self._broker.positions[record["code"]] = self._broker.positions.get(record["code"], 0) + filled_quantity
        else:
            available = self._broker.sellable.get(record["code"], 0)
            if filled_quantity > available:
                raise ValueError("迟到卖出超过T+1可卖数量")
            self._broker.cash += price * filled_quantity
            self._broker.positions[record["code"]] = self._broker.positions.get(record["code"], 0) - filled_quantity
            self._broker.sellable[record["code"]] = available - filled_quantity
        record["filled_quantity"] = filled_quantity
        record["status"] = "FILLED" if filled_quantity == record["quantity"] else "PARTIAL"
        self._seen_fills.add(fill_id)
        self.cash = self._broker.cash
        self.positions = dict(self._broker.positions)
        self.sellable = dict(self._broker.sellable)
        self._events.append(SandboxEvent("LATE_FILL", client_order_id, filled_at, dict(record)))
        return record

    def cancel(self, client_order_id: str, cancelled_at: datetime) -> dict:
        if not self.connected:
            raise ConnectionError("沙盒未连接")
        if client_order_id not in self._orders:
            raise ValueError("未知订单不能撤销")
        record = self._orders[client_order_id]
        if record["status"] in {"FILLED", "REJECTED", "CANCELLED"}:
            raise ValueError("终态订单不能撤销")
        record["status"] = "CANCELLED"
        self._events.append(SandboxEvent("CANCELLED", client_order_id, cancelled_at, dict(record)))
        return record

    def poll_events(self) -> tuple[dict, ...]:
        return tuple(
            {"kind": item.kind, "client_order_id": item.client_order_id,
             "at": item.at.isoformat(), "payload": item.payload}
            for item in self._events
        )

    def snapshot(self) -> dict:
        assert self._broker is not None
        snap = self._broker.snapshot()
        snap["connected"] = self.connected
        snap["session_id"] = self.session_id
        return snap

    def reconcile(self, local_cash: Decimal, local_positions: dict[str, int]) -> dict:
        assert self._broker is not None
        return self._broker.reconcile(local_cash, local_positions)

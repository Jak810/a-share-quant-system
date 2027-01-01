"""Isolated PAPER broker boundary.

PaperBroker is the only implementation in Phase 1. Strategy, risk and research
modules must not import this module. There is no live-order path.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from .simulated_broker import SimulatedBroker, SimulatedQuote


LIVE_PERMISSION = False


class BrokerAdapter(Protocol):
    def submit_simulated(self, *, order_id: str, code: str, side: str, quantity: int,
                         quote: SimulatedQuote, submitted_at: datetime) -> dict: ...


@dataclass
class PaperBroker:
    """SIMULATED/PAPER broker. Fills are not real executions."""

    broker: SimulatedBroker
    label: str = "SIMULATED/PAPER"

    def submit_simulated(self, *, order_id: str, code: str, side: str, quantity: int,
                         quote: SimulatedQuote, submitted_at: datetime) -> dict:
        if side not in {"buy", "sell"}:
            raise ValueError("只做多账户只接受买入或卖出已有持仓")
        order = self.broker.submit(
            order_id=order_id, code=code, side=side, quantity=quantity,
            quote=quote, submitted_at=submitted_at,
        )
        return {
            "order_id": order.order_id,
            "status": order.status,
            "filled_quantity": order.filled_quantity,
            "label": self.label,
            "live_permission": False,
            "execution_venue": "PAPER",
        }


def reject_live_order(*_args, **_kwargs):
    raise PermissionError("没有实盘下单路径")

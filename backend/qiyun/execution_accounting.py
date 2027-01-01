"""Integrated paper execution and accounting facade.

Signals, exit intents, orders, fills and positions stay separate. This module
reuses the existing paper ledger, exit-intent store, simulated broker and
reconciliation helpers. It never connects to a live broker.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from .exit_intent import ExitIntentStore, ORDER_BLOCKED, ORDER_FILLED, ORDER_PARTIAL
from .ledger import Fill, PaperLedger, Side
from .simulated_broker import SimulatedBroker, SimulatedQuote


@dataclass(frozen=True)
class ExecutionCycleResult:
    order_id: str
    status: str
    filled_quantity: int
    cash: float
    position: int
    intent_status: str | None


class PaperExecutionAccounting:
    def __init__(self, *, ledger: PaperLedger, broker: SimulatedBroker,
                 intent_store: ExitIntentStore, account_id: str = "paper"):
        self.ledger = ledger
        self.broker = broker
        self.intents = intent_store
        self.account_id = account_id
        self.seen_reports: set[str] = set()

    def submit_signal(
        self, *, signal_id: str, code: str, side: Side, quantity: int,
        quote: SimulatedQuote, submitted_at: datetime, strategy_id: str,
        exit_reason: str = "signal",
    ) -> ExecutionCycleResult:
        if signal_id in self.seen_reports:
            raise ValueError("重复信号/回报，拒绝再次入账")
        if side == Side.SELL:
            self.intents.create_intent(
                intent_id=signal_id, account_id=self.account_id, instrument=code,
                strategy_id=strategy_id, exit_reason=exit_reason, quantity=quantity,
                created_at=submitted_at, source_order_id=signal_id,
            )
            sellable = self.ledger.sellable_quantity(code, submitted_at.date())
            if quantity > sellable:
                self.intents.submit_order(
                    intent_id=signal_id, order_id=f"{signal_id}:t1", quantity=quantity,
                    submitted_at=submitted_at, session_date=submitted_at.date(), reason="t_plus_one",
                )
                self.intents.record_order_outcome(
                    order_id=f"{signal_id}:t1", status=ORDER_BLOCKED,
                    occurred_at=submitted_at, reason="t_plus_one",
                )
                self.seen_reports.add(signal_id)
                intent = self.intents.get_intent(signal_id)
                return ExecutionCycleResult(signal_id, "BLOCKED", 0, self.ledger.cash,
                                            self.ledger.quantity(code), intent.status)
            self.broker.sellable[code] = sellable
        order = self.broker.submit(
            order_id=signal_id, code=code, side=side.value, quantity=quantity,
            quote=quote, submitted_at=submitted_at,
        )
        filled = order.filled_quantity
        if filled:
            fill = Fill(
                signal_id, code, side, filled, float(quote.price), 0.0,
                submitted_at, "simulated-broker",
            )
            self.ledger.apply(fill)
        if side == Side.SELL:
            self.intents.submit_order(
                intent_id=signal_id, order_id=f"{signal_id}:attempt", quantity=quantity,
                submitted_at=submitted_at, session_date=submitted_at.date(), reason="paper_submit",
            )
            if order.status == "FILLED":
                self.intents.record_order_outcome(
                    order_id=f"{signal_id}:attempt", status=ORDER_FILLED,
                    occurred_at=submitted_at, reason="filled", filled_quantity=filled,
                )
                self.intents.confirm_position_closed(
                    intent_id=signal_id, position_quantity=self.ledger.quantity(code),
                    occurred_at=submitted_at,
                )
            elif order.status == "PARTIAL":
                self.intents.record_order_outcome(
                    order_id=f"{signal_id}:attempt", status=ORDER_PARTIAL,
                    occurred_at=submitted_at, reason="partial", filled_quantity=filled,
                )
            else:
                self.intents.record_order_outcome(
                    order_id=f"{signal_id}:attempt", status=ORDER_BLOCKED,
                    occurred_at=submitted_at, reason=order.reason or order.status,
                )
        self.seen_reports.add(signal_id)
        intent_status = None
        if side == Side.SELL:
            intent_status = self.intents.get_intent(signal_id).status
        recon = self.broker.reconcile(Decimal(str(round(self.ledger.cash, 2))), {
            code: self.ledger.quantity(code)
        })
        if not recon["matched"] and order.status in {"FILLED", "PARTIAL"}:
            # Simulated broker cash is Decimal without fees; tolerate fee-less paper fills.
            if abs(float(self.broker.cash) - self.ledger.cash) > 1e-6:
                raise ValueError("模拟券商与纸面账本现金不一致")
        return ExecutionCycleResult(
            signal_id, order.status, filled, self.ledger.cash,
            self.ledger.quantity(code), intent_status,
        )

    def cancel_exchange_order(self, order_id: str, *, occurred_at: datetime) -> str:
        intent = self.intents.cancel_order(
            order_id=order_id, occurred_at=occurred_at, reason="exchange_cancel",
            authority="simulated-broker",
        )
        return intent.status

    def recover(self, *, recovered_at: datetime):
        return self.intents.recover_active_intents(recovered_at=recovered_at)

"""Explicit A-share trading-rule helpers for research simulation.

Rules are never inferred from ticker prefixes. Callers must supply board,
instrument type and effective-dated flags. This module does not connect to a
broker or certify official exchange rule databases.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


MAIN_BOARD_LOT = 100
STAR_BOARD_LOT = 200
CHINEXT_LOT = 100
ETF_LOT = 100


@dataclass(frozen=True)
class InstrumentTradingRule:
    code: str
    board: str
    is_etf: bool
    is_st: bool
    lot_size: int
    t_plus: int
    limit_pct: float | None
    as_of: date
    source: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.board.strip() or not self.source.strip():
            raise ValueError("交易规则必须包含证券、板块和来源")
        if type(self.is_etf) is not bool or type(self.is_st) is not bool:
            raise ValueError("ETF/ST标志必须为bool")
        if self.lot_size <= 0 or self.lot_size % 100:
            raise ValueError("交易单位必须为正的100股整数倍")
        if self.t_plus not in {0, 1}:
            raise ValueError("结算周期只接受显式T+0或T+1")
        if self.limit_pct is not None and not 0 < self.limit_pct <= 1:
            raise ValueError("涨跌幅限制必须为(0,1]或未知")
        if type(self.as_of) is not date:
            raise ValueError("规则时点必须为date")


def resolve_instrument_rule(
    *,
    code: str,
    board: str,
    is_etf: bool,
    is_st: bool,
    as_of: date,
    source: str,
    explicit_lot_size: int | None = None,
    explicit_t_plus: int | None = None,
    explicit_limit_pct: float | None = None,
) -> InstrumentTradingRule:
    """Build a rule object from explicit attributes; never guess from the ticker."""
    if explicit_lot_size is None:
        if is_etf:
            lot = ETF_LOT
        elif board == "STAR":
            lot = STAR_BOARD_LOT
        elif board in {"MAIN", "CHINEXT", "BSE"}:
            lot = CHINEXT_LOT if board == "CHINEXT" else MAIN_BOARD_LOT
        else:
            raise ValueError("未知板块不得推断交易单位")
    else:
        lot = explicit_lot_size
    if explicit_t_plus is None:
        t_plus = 0 if is_etf else 1
    else:
        t_plus = explicit_t_plus
    if explicit_limit_pct is None:
        if is_etf:
            limit = 0.10
        elif is_st:
            limit = 0.05
        elif board in {"STAR", "CHINEXT"}:
            limit = 0.20
        elif board == "BSE":
            limit = 0.30
        elif board == "MAIN":
            limit = 0.10
        else:
            raise ValueError("未知板块不得推断涨跌幅")
    else:
        limit = explicit_limit_pct
    return InstrumentTradingRule(
        code, board, is_etf, is_st, lot, t_plus, limit, as_of, source,
    )


def validate_order_quantity(quantity: int, rule: InstrumentTradingRule, *, side: str) -> None:
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("订单数量必须为正整数")
    if side == "buy" and quantity % rule.lot_size:
        raise ValueError("买入数量必须符合该证券交易单位")
    if side == "sell" and quantity % rule.lot_size and quantity > rule.lot_size:
        # Residual odd lots may be sold in full, but mixed odd+lot sells are rejected.
        if quantity % rule.lot_size:
            raise ValueError("卖出数量必须为整手，或一次性卖出不足一手的零股余额")

"""Risk-budget position sizing for research and paper simulation.

This module computes whole-lot share counts from explicit cash, stop distance
and approved hard caps. It never creates orders or grants trading permission.
"""
from __future__ import annotations

from math import isfinite

from .backtest import FeeSchedule, FeeScheduleBook
from .ledger import Side
from .models import MAX_ORDER_SHARES, RiskConfig


def size_long_quantity(
    *,
    cash: float,
    equity: float,
    price: float,
    stop_distance_pct: float,
    fees: FeeSchedule | FeeScheduleBook,
    risk_config: RiskConfig,
    fee_date=None,
) -> int:
    """Return a whole-lot buy quantity that respects risk, exposure and cash."""
    if not isinstance(risk_config, RiskConfig):
        raise TypeError("risk_config必须为RiskConfig")
    if not isinstance(fees, (FeeSchedule, FeeScheduleBook)):
        raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")
    values = (cash, equity, price, stop_distance_pct)
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not isfinite(value) for value in values):
        raise ValueError("仓位计算输入必须为有限数值")
    if cash < 0 or equity <= 0 or price <= 0 or not 0 < stop_distance_pct < 1:
        raise ValueError("仓位计算的现金、权益、价格或止损距离无效")

    fee_schedule = fees.for_date(fee_date) if isinstance(fees, FeeScheduleBook) else fees
    slipped = price * (1 + fee_schedule.slippage_bps / 10000)
    per_share_risk = slipped * stop_distance_pct
    risk_budget = equity * risk_config.risk_per_trade
    single_name_room = equity * risk_config.max_single_name
    total_exposure_room = equity * risk_config.max_total_exposure
    if per_share_risk <= 0 or not isfinite(slipped) or slipped <= 0:
        raise ValueError("仓位计算的成交价格或每股风险无效")

    max_shares = min(
        MAX_ORDER_SHARES,
        int(risk_budget / per_share_risk),
        int(single_name_room / slipped),
        int(total_exposure_room / slipped),
        int(cash / slipped) if slipped else 0,
    )
    max_units = max(0, max_shares // risk_config.lot_size)
    low, high = 0, max_units
    while low < high:
        middle = (low + high + 1) // 2
        shares = middle * risk_config.lot_size
        fee = fee_schedule.calculate(Side.BUY, shares, slipped)
        total_cost = shares * slipped + fee
        if isfinite(total_cost) and total_cost <= cash:
            low = middle
        else:
            high = middle - 1
    quantity = low * risk_config.lot_size
    return quantity if quantity >= risk_config.lot_size else 0

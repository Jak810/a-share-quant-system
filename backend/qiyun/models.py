from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from math import isfinite
from numbers import Real
from typing import Optional


def _finite_number(value: object) -> bool:
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return isfinite(value)
    except (TypeError, ValueError, OverflowError):
        return False


class Market(str, Enum):
    SSE = "SSE"; SZSE = "SZSE"; BSE = "BSE"

class AuthorizationStage(str, Enum):
    ANALYSIS = "analysis"
    PAPER = "paper"
    MANUAL_LIVE = "manual_live"
    GUARDED_AUTO = "guarded_auto"

@dataclass(frozen=True)
class Bar:
    code: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    source: str
    adjusted: str = "未注明"

@dataclass(frozen=True)
class Quote:
    code: str
    price: float
    timestamp: datetime
    source: str
    delayed: Optional[bool]
    market: Market

@dataclass(frozen=True)
class Position:
    code: str
    shares: int
    cost: float
    market_price: Optional[float] = None
    sellable_shares: int = 0
    stop: Optional[float] = None

    def __post_init__(self) -> None:
        if isinstance(self.shares, bool) or not isinstance(self.shares, int) or self.shares <= 0:
            raise ValueError("持仓股数必须为正整数")
        if not _finite_number(self.cost) or self.cost <= 0:
            raise ValueError("持仓成本必须为有限正数")
        if self.market_price is not None and (
            not _finite_number(self.market_price) or self.market_price <= 0
        ):
            raise ValueError("持仓现价必须为有限正数")
        if (isinstance(self.sellable_shares, bool)
                or not isinstance(self.sellable_shares, int)
                or not 0 <= self.sellable_shares <= self.shares):
            raise ValueError("可卖股数必须是范围内的非负整数")
        if self.stop is not None and (
            not _finite_number(self.stop) or self.stop <= 0
        ):
            raise ValueError("持仓止损价必须为有限正数")

@dataclass(frozen=True)
class Account:
    total_asset: Optional[float]
    cash: Optional[float]
    positions: tuple[Position, ...] = field(default_factory=tuple)
    day_pnl: Optional[float] = None
    peak_asset: Optional[float] = None

    def __post_init__(self) -> None:
        if self.total_asset is not None and (
            not _finite_number(self.total_asset) or self.total_asset <= 0
        ):
            raise ValueError("总资产必须为有限正数或未知")
        if self.cash is not None and (
            not _finite_number(self.cash) or self.cash < 0
        ):
            raise ValueError("现金必须为有限非负数或未知")
        if self.day_pnl is not None and not _finite_number(self.day_pnl):
            raise ValueError("当日盈亏必须为有限数或未知")
        if self.peak_asset is not None and (
            not _finite_number(self.peak_asset) or self.peak_asset <= 0
        ):
            raise ValueError("历史峰值资产必须为有限正数或未知")

@dataclass(frozen=True)
class RiskConfig:
    risk_per_trade: float = 0.02
    max_single_name: float = 0.25
    max_total_exposure: float = 0.50
    max_stop_distance: float = 0.10
    max_daily_loss: float = 0.03  # 暂定保守默认，需用户确认
    max_drawdown: float = 0.15   # 暂定保守默认，需用户确认
    lot_size: int = 100

    def __post_init__(self) -> None:
        values = (
            self.risk_per_trade, self.max_single_name, self.max_total_exposure,
            self.max_stop_distance, self.max_daily_loss, self.max_drawdown,
        )
        try:
            finite = all(_finite_number(value) for value in values)
        except (TypeError, ValueError, OverflowError):
            finite = False
        if not finite:
            raise ValueError("风控配置必须为有限数值")
        if isinstance(self.lot_size, bool) or not isinstance(self.lot_size, int) or self.lot_size <= 0:
            raise ValueError("每手股数必须为正整数")

@dataclass(frozen=True)
class Decision:
    allowed: bool
    shares: int
    reason: str
    risk_budget: float = 0.0
    estimated_cost: float = 0.0

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from math import isfinite
from numbers import Integral, Real
from typing import Optional

MAX_ORDER_SHARES = 100_000_000
MAX_POSITION_SHARES = 2**63 - 1


def _finite_number(value: object) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value))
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
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("持仓证券代码不能为空")
        if isinstance(self.shares, bool) or not isinstance(self.shares, Integral) or self.shares <= 0:
            raise ValueError("持仓股数必须为正整数")
        if self.shares > MAX_POSITION_SHARES:
            raise ValueError("持仓股数超出支持范围")
        if not _finite_number(self.cost) or float(self.cost) <= 0:
            raise ValueError("持仓成本必须为有限正数")
        if self.market_price is not None and (
            not _finite_number(self.market_price) or float(self.market_price) <= 0
        ):
            raise ValueError("持仓现价必须为有限正数")
        if (isinstance(self.sellable_shares, bool)
                or not isinstance(self.sellable_shares, Integral)
                or not 0 <= self.sellable_shares <= self.shares):
            raise ValueError("可卖股数必须是范围内的非负整数")
        if self.stop is not None and (
            not _finite_number(self.stop) or float(self.stop) <= 0
        ):
            raise ValueError("持仓止损价必须为有限正数")
        object.__setattr__(self, "cost", float(self.cost))
        object.__setattr__(self, "shares", int(self.shares))
        object.__setattr__(self, "sellable_shares", int(self.sellable_shares))
        if self.market_price is not None:
            object.__setattr__(self, "market_price", float(self.market_price))
        if self.stop is not None:
            object.__setattr__(self, "stop", float(self.stop))

@dataclass(frozen=True)
class Account:
    total_asset: Optional[float]
    cash: Optional[float]
    positions: tuple[Position, ...] = field(default_factory=tuple)
    day_pnl: Optional[float] = None
    peak_asset: Optional[float] = None

    def __post_init__(self) -> None:
        if self.total_asset is not None and (
            not _finite_number(self.total_asset) or float(self.total_asset) <= 0
        ):
            raise ValueError("总资产必须为有限正数或未知")
        if self.cash is not None and (
            not _finite_number(self.cash) or float(self.cash) < 0
        ):
            raise ValueError("现金必须为有限非负数或未知")
        if self.day_pnl is not None and not _finite_number(self.day_pnl):
            raise ValueError("当日盈亏必须为有限数或未知")
        if self.peak_asset is not None and (
            not _finite_number(self.peak_asset) or float(self.peak_asset) <= 0
        ):
            raise ValueError("历史峰值资产必须为有限正数或未知")
        if not isinstance(self.positions, (tuple, list)) or any(
            not isinstance(position, Position) for position in self.positions
        ):
            raise ValueError("账户持仓必须为Position序列")
        for field_name in ("total_asset", "cash", "day_pnl", "peak_asset"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, float(value))
        object.__setattr__(self, "positions", tuple(self.positions))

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
        # These three ceilings are approved account-level hard limits. Strategy
        # configuration may tighten them, but must never be able to widen them.
        ranges = {
            "risk_per_trade": (0.0, 0.02),
            "max_single_name": (0.0, 0.25),
            "max_total_exposure": (0.0, 0.50),
            "max_stop_distance": (0.0, 0.5),
            "max_daily_loss": (0.0, 0.20),
            "max_drawdown": (0.0, 0.50),
        }
        for field_name, (minimum, maximum) in ranges.items():
            value = getattr(self, field_name)
            if (not _finite_number(value)
                    or not minimum <= float(value) <= maximum):
                raise ValueError(f"{field_name}必须为[{minimum}, {maximum}]范围内的有限比例")
            object.__setattr__(self, field_name, float(value))
        if (isinstance(self.lot_size, bool) or not isinstance(self.lot_size, Integral)
                or not 100 <= self.lot_size <= 1_000_000 or self.lot_size % 100):
            raise ValueError("每手股数必须为100到1000000之间的100股整数倍")
        object.__setattr__(self, "lot_size", int(self.lot_size))

@dataclass(frozen=True)
class Decision:
    allowed: bool
    shares: int
    reason: str
    risk_budget: float = 0.0
    estimated_cost: float = 0.0

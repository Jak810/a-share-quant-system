from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from math import isfinite
from typing import Optional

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

@dataclass(frozen=True)
class Account:
    total_asset: Optional[float]
    cash: Optional[float]
    positions: tuple[Position, ...] = field(default_factory=tuple)
    day_pnl: Optional[float] = None
    peak_asset: Optional[float] = None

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
            finite = all(isfinite(float(value)) for value in values)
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

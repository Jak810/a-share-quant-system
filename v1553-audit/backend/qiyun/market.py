from datetime import datetime, time
from .models import Market

# 交易日必须由可靠交易日历注入；本模块只判断时段，不猜测节假日。
def session_of(ts: datetime) -> str:
    t = ts.time()
    if time(9, 15) <= t < time(9, 25): return "opening_auction"
    if time(9, 25) <= t < time(9, 30): return "auction_freeze"
    if time(9, 30) <= t < time(11, 30): return "morning_continuous"
    if time(11, 30) <= t < time(13, 0): return "lunch_break"
    if time(13, 0) <= t < time(14, 57): return "afternoon_continuous"
    if time(14, 57) <= t <= time(15, 0): return "closing_auction"
    return "closed"

def is_continuous_trading(ts: datetime) -> bool:
    return session_of(ts) in {"morning_continuous", "afternoon_continuous"}

def lot_size(market: Market, board: str = "main", side: str = "buy") -> int:
    # A股普通股票买入按100股整数倍；卖出零股等细则需按交易所/券商规则再校验。
    if side == "buy": return 100
    return 1

def price_limit_pct(market: Market, board: str, st: bool = False,
                    listing_day: int = 999, rule_date: str = "") -> float | None:
    """保守规则接口。新股上市初期、特殊证券和规则切换日返回 None，要求外部规则库确认。"""
    if listing_day <= 5 or listing_day < 1: return None
    if market == Market.BSE: return 0.30
    if board in {"chinext", "star"}: return 0.20
    if market in {Market.SSE, Market.SZSE} and board == "main": return 0.05 if st else 0.10
    return None

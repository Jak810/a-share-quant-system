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
BSE_MIN_BUY = 100
RULE_CHANGE_DATE = date(2026, 7, 6)

# Official texts verified 2026-12-31:
# SSE trading rules 2026 revision, 上证发〔2026〕41号, published 2026-04-24, effective 2026-07-06.
# SZSE trading rules 2026 revision, published 2026-04-24, effective 2026-07-06.
# BSE trading rules, 北证公告〔2026〕17号, published 2026-04-24, effective 2026-07-06,
# except deferred articles including post-close fixed-price trading 3.7.1-3.7.10.
RULE_SOURCES = (
    "https://www.sse.com.cn/lawandrules/sselawsrules2025/trade/universal/c/c_20260424_10816492.shtml",
    "https://www.szse.cn/www/lawrules/rule/trade/t20260424_620190.html",
    "http://www.bse.cn/jygl_list/200028217.html",
)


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
        if self.lot_size <= 0:
            raise ValueError("交易单位必须为正")
        if self.board == "STAR" and not self.is_etf and self.lot_size != STAR_BOARD_LOT:
            raise ValueError("科创板最小买入数量为200股")
        if self.board == "BSE" and not self.is_etf and self.lot_size != BSE_MIN_BUY:
            raise ValueError("北交所最小买入数量为100股")
        elif self.lot_size % 100:
            raise ValueError("主板、创业板和ETF买入数量必须为100股整数倍")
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
    no_price_limit: bool = False,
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
        if is_etf:
            raise ValueError("ETF结算周期因品种而异，必须显式提供T+0或T+1，不得一律假设T+0")
        t_plus = 1
    else:
        t_plus = explicit_t_plus
    if type(no_price_limit) is not bool:
        raise ValueError("no_price_limit必须为bool")
    if explicit_limit_pct is None and no_price_limit:
        limit = None
    elif explicit_limit_pct is None:
        if is_etf:
            raise ValueError("ETF涨跌幅必须显式提供，不得猜测")
        elif is_st:
            limit = _st_limit(board, as_of)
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


def _st_limit(board: str, as_of: date) -> float:
    if board in {"STAR", "CHINEXT"}:
        return 0.20
    if board == "BSE":
        return 0.30
    if board != "MAIN":
        raise ValueError("未知板块不得推断涨跌幅")
    # Main-board ST/*ST was 5% before 2026-07-06 and 10% from that date.
    return 0.10 if as_of >= RULE_CHANGE_DATE else 0.05


def validate_order_quantity(quantity: int, rule: InstrumentTradingRule, *, side: str) -> None:
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("订单数量必须为正整数")
    if side not in {"buy", "sell"}:
        raise ValueError("side必须为buy或sell")
    if side == "sell":
        # Odd-lot sells are allowed. A residual below the minimum lot must be
        # sold in one order; callers that know the remaining position enforce that.
        return
    if rule.board == "STAR" and not rule.is_etf:
        if quantity < STAR_BOARD_LOT:
            raise ValueError("科创板买入不得低于200股")
        return
    if rule.board == "BSE" and not rule.is_etf:
        if quantity < BSE_MIN_BUY:
            raise ValueError("北交所买入不得低于100股")
        return
    if quantity % 100:
        raise ValueError("买入数量必须为100股整数倍")


def classify_ashare_session(
    hour: int, minute: int, *,
    exchange: str | None = None,
    is_etf: bool = False,
    as_of: date | None = None,
) -> str:
    stamp = hour * 60 + minute
    if 9 * 60 + 15 <= stamp < 9 * 60 + 25:
        return "opening_auction"
    if 9 * 60 + 25 <= stamp < 9 * 60 + 30:
        return "auction_freeze"
    if 9 * 60 + 30 <= stamp < 11 * 60 + 30:
        return "morning_continuous"
    if 11 * 60 + 30 <= stamp < 13 * 60:
        return "lunch_break"
    if 13 * 60 <= stamp < 14 * 60 + 57:
        return "afternoon_continuous"
    if 14 * 60 + 57 <= stamp < 15 * 60:
        day = as_of or date.today()
        # Before 2026-07-06, SSE funds stayed in continuous trading until 15:00.
        if exchange == "SSE" and is_etf and day < RULE_CHANGE_DATE:
            return "afternoon_continuous"
        return "closing_auction"
    if 15 * 60 + 5 <= stamp < 15 * 60 + 30:
        day = as_of or date.today()
        if exchange == "BSE":
            return "post_close_unverified"
        if exchange in {None, "SSE", "SZSE"} and day >= RULE_CHANGE_DATE:
            return "post_close_fixed_price"
        if exchange in {"SSE", "SZSE"} and day < RULE_CHANGE_DATE:
            return "closed"
        return "post_close_fixed_price"
    return "closed"


# SSE/SZSE notice: 2027-01-01 through 2027-01-03 and 2027-02-05 through
# 2027-02-14 are closed. Weekends inside those spans are included; other
# weekends are also closed. This list is the published holiday closure, not a
# substitute for a later exchange amendment.
HOLIDAY_CLOSURES_2027 = (
    (date(2027, 1, 1), date(2027, 1, 3)),
    (date(2027, 2, 5), date(2027, 2, 14)),
)


def is_exchange_open(day: date) -> bool:
    if type(day) is not date:
        raise ValueError("交易日必须为date")
    if day.weekday() >= 5:
        return False
    return not any(start <= day <= end for start, end in HOLIDAY_CLOSURES_2027)


def etf_settlement_t_plus(kind: str) -> int:
    """Qualifying ETFs may be T+0; ordinary equity ETFs stay T+1.

    The caller must name the ETF kind. The code prefix is not used.
    """
    if kind in {"cross_border", "bond", "gold", "money"}:
        return 0
    if kind in {"equity", "ordinary"}:
        return 1
    raise ValueError("ETF结算周期必须按品种显式给出，不得从代码猜测")


def cancel_allowed(hour: int, minute: int) -> bool:
    """Opening 09:20-09:25 and closing 14:57-15:00 reject cancels."""
    stamp = hour * 60 + minute
    if 9 * 60 + 20 <= stamp < 9 * 60 + 25:
        return False
    if 14 * 60 + 57 <= stamp < 15 * 60:
        return False
    return True


def validate_price_limit(price: float, prev_close: float, rule: InstrumentTradingRule) -> None:
    if rule.limit_pct is None:
        raise ValueError("缺少涨跌幅规则，拒绝推断")
    if price <= 0 or prev_close <= 0:
        raise ValueError("价格必须为正")
    move = abs(price / prev_close - 1.0)
    if move > rule.limit_pct + 1e-12:
        raise ValueError("委托价格超出该证券涨跌幅限制")


def estimate_market_impact_bps(quantity: int, average_amount: float, participation_cap: float = 0.1) -> float:
    if quantity <= 0 or average_amount <= 0 or not 0 < participation_cap <= 1:
        raise ValueError("冲击成本参数无效")
    participation = min(1.0, quantity * 10.0 / average_amount)
    if participation > participation_cap:
        raise ValueError("预计参与率超过流动性上限")
    return 10.0 * (participation ** 0.5) * 100

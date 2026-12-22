"""Paper-trading order planning only. No broker connectivity or order submission."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from math import isfinite
from numbers import Integral
from .models import AuthorizationStage, MAX_ORDER_SHARES, Position

@dataclass(frozen=True)
class FeeSchedule:
    effective_from: date
    commission_rate: Decimal
    min_commission: Decimal
    stamp_duty_sell_rate: Decimal
    transfer_fee_rate: Decimal = Decimal('0')

    def __post_init__(self) -> None:
        if not isinstance(self.effective_from, date):
            raise ValueError("费用生效日期无效")
        for name in ("commission_rate", "stamp_duty_sell_rate", "transfer_fee_rate"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite() or not 0 <= value <= 1:
                raise ValueError(f"{name}必须为[0, 1]内的有限Decimal")
        if (not isinstance(self.min_commission, Decimal)
                or not self.min_commission.is_finite() or self.min_commission < 0):
            raise ValueError("最低佣金必须为有限非负Decimal")

@dataclass(frozen=True)
class CostBreakdown:
    commission: Decimal
    stamp_duty: Decimal
    transfer_fee: Decimal
    total: Decimal

def estimate_cost(amount: Decimal, side: str, schedule: FeeSchedule) -> CostBreakdown:
    if not isinstance(amount, Decimal) or not amount.is_finite() or amount <= 0:
        raise ValueError('成交金额必须为有限正Decimal')
    if not isinstance(side, str) or side not in {'buy', 'sell'}:
        raise ValueError('side 必须为 buy 或 sell')
    if not isinstance(schedule, FeeSchedule):
        raise ValueError('费用规则类型无效')
    try:
        commission = max(amount * schedule.commission_rate, schedule.min_commission)
        stamp = amount * schedule.stamp_duty_sell_rate if side == 'sell' else Decimal('0')
        transfer = amount * schedule.transfer_fee_rate
        q = lambda x: x.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        commission, stamp, transfer = q(commission), q(stamp), q(transfer)
        total = q(commission + stamp + transfer)
    except DecimalException as exc:
        raise ValueError("费用计算超出Decimal有效范围") from exc
    return CostBreakdown(commission, stamp, transfer, total)

def t_plus_one_sellable(position: Position, trade_date: date, buy_date: date) -> int:
    """同日买入的普通A股不计入可卖数量；实际还需核对证券品种及交易所规则。"""
    if (not isinstance(position, Position) or not isinstance(trade_date, date)
            or not isinstance(buy_date, date)):
        raise ValueError("持仓或交易日期类型无效")
    # A position cannot be sold before its acquisition date; on the acquisition
    # date ordinary A-shares remain T+1 locked. ETF-specific T+0 rules must use
    # a separate, explicitly instrument-aware policy.
    if trade_date <= buy_date:
        return 0
    return min(max(position.sellable_shares, 0), max(position.shares, 0))

@dataclass(frozen=True)
class PaperOrder:
    code: str
    side: str
    shares: int
    limit_price: Decimal
    reason: str
    status: str = 'PAPER_ONLY_NOT_SUBMITTED'

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("证券代码不能为空")
        if not isinstance(self.side, str) or self.side not in {'buy', 'sell'}:
            raise ValueError("订单方向无效")
        if (isinstance(self.shares, bool) or not isinstance(self.shares, Integral)
                or not 1 <= self.shares <= MAX_ORDER_SHARES):
            raise ValueError("订单股数必须为支持范围内的正整数")
        if self.side == 'buy' and self.shares % 100:
            raise ValueError("普通A股买入须按100股整手")
        try:
            valid_price = (isinstance(self.limit_price, Decimal)
                           and self.limit_price.is_finite()
                           and self.limit_price > 0
                           and isfinite(float(self.limit_price))
                           and float(self.limit_price) > 0)
        except (TypeError, ValueError, OverflowError):
            valid_price = False
        if not valid_price:
            raise ValueError("订单限价必须为有限正Decimal")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("订单原因不能为空")
        if self.status != 'PAPER_ONLY_NOT_SUBMITTED':
            raise ValueError("订单状态无效")
        object.__setattr__(self, "shares", int(self.shares))


def create_paper_order(code: str, side: str, shares: int, limit_price: Decimal,
                       reason: str, stage: AuthorizationStage) -> PaperOrder:
    if not isinstance(stage, AuthorizationStage):
        raise PermissionError('授权阶段无效')
    if stage == AuthorizationStage.ANALYSIS:
        raise PermissionError('分析阶段不生成模拟订单')
    if stage not in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}:
        raise PermissionError('当前版本不支持自动执行授权')
    return PaperOrder(code, side, shares, limit_price, reason)

"""Paper-trading order planning only. No broker connectivity or order submission."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from .models import AuthorizationStage, Position

@dataclass(frozen=True)
class FeeSchedule:
    effective_from: date
    commission_rate: Decimal
    min_commission: Decimal
    stamp_duty_sell_rate: Decimal
    transfer_fee_rate: Decimal = Decimal('0')

@dataclass(frozen=True)
class CostBreakdown:
    commission: Decimal
    stamp_duty: Decimal
    transfer_fee: Decimal
    total: Decimal

def estimate_cost(amount: Decimal, side: str, schedule: FeeSchedule) -> CostBreakdown:
    if amount <= 0: raise ValueError('成交金额必须为正数')
    if side not in {'buy', 'sell'}: raise ValueError('side 必须为 buy 或 sell')
    commission = max(amount * schedule.commission_rate, schedule.min_commission)
    stamp = amount * schedule.stamp_duty_sell_rate if side == 'sell' else Decimal('0')
    transfer = amount * schedule.transfer_fee_rate
    q = lambda x: x.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    commission, stamp, transfer = q(commission), q(stamp), q(transfer)
    return CostBreakdown(commission, stamp, transfer, q(commission + stamp + transfer))

def t_plus_one_sellable(position: Position, trade_date: date, buy_date: date) -> int:
    """同日买入的普通A股不计入可卖数量；实际还需核对证券品种及交易所规则。"""
    if trade_date <= buy_date: return min(max(position.sellable_shares, 0), max(position.shares, 0)) if trade_date < buy_date else 0
    return min(max(position.sellable_shares, 0), max(position.shares, 0))

@dataclass(frozen=True)
class PaperOrder:
    code: str
    side: str
    shares: int
    limit_price: Decimal
    reason: str
    status: str = 'PAPER_ONLY_NOT_SUBMITTED'

def create_paper_order(code: str, side: str, shares: int, limit_price: Decimal,
                       reason: str, stage: AuthorizationStage) -> PaperOrder:
    if stage == AuthorizationStage.ANALYSIS:
        raise PermissionError('分析阶段不生成模拟订单')
    if stage not in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}:
        raise PermissionError('当前版本不支持自动执行授权')
    if side not in {'buy', 'sell'} or shares <= 0 or limit_price <= 0:
        raise ValueError('订单参数无效')
    if side == 'buy' and shares % 100 != 0:
        raise ValueError('普通A股买入须按100股整手')
    return PaperOrder(code, side, shares, limit_price, reason)

"""Fail-closed central order/portfolio risk revaluation (paper/reference only).

This module computes a conservative stop-loss exposure snapshot from an explicit,
complete portfolio snapshot. It does not authenticate market/account data and is
not a broker authorization or production risk service.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from typing import Iterable

from .risk_policy import RiskPolicySnapshot


def _d(value: object, field: str, *, positive: bool = False, nonnegative: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field}必须是有限数值")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field}必须是有限数值") from None
    if not result.is_finite() or (positive and result <= 0) or (nonnegative and result < 0):
        raise ValueError(f"{field}数值范围无效")
    return result


@dataclass(frozen=True)
class RiskPosition:
    instrument: str
    quantity: int
    market_price: Decimal
    stop_price: Decimal
    sellable_quantity: int


@dataclass(frozen=True)
class RevaluationResult:
    allowed: bool
    policy_id: str
    policy_version: str
    policy_sha256: str
    portfolio_risk_before: Decimal
    portfolio_risk_after: Decimal
    incremental_risk_charge: Decimal
    estimated_execution_cost: Decimal
    claimed_risk_amount: Decimal | None
    digest: str
    reason: str


class CentralRiskRevaluationService:
    """Revalue the whole portfolio before accepting an order risk claim."""

    def __init__(self, policy: RiskPolicySnapshot):
        if not isinstance(policy, RiskPolicySnapshot):
            raise ValueError("必须注入中央风险政策快照")
        self.policy = policy

    @staticmethod
    def _portfolio_risk(positions: Iterable[RiskPosition]) -> Decimal:
        total = Decimal("0")
        seen: set[str] = set()
        for p in positions:
            if not isinstance(p, RiskPosition) or not p.instrument or p.instrument in seen:
                raise ValueError("持仓快照类型无效或证券重复")
            seen.add(p.instrument)
            if (isinstance(p.quantity, bool) or not isinstance(p.quantity, int) or p.quantity < 0
                    or isinstance(p.sellable_quantity, bool) or not isinstance(p.sellable_quantity, int)
                    or not 0 <= p.sellable_quantity <= p.quantity):
                raise ValueError("持仓数量或可卖数量无效")
            mark = _d(p.market_price, "持仓现价", positive=True)
            stop = _d(p.stop_price, "持仓止损价", positive=True)
            if stop >= mark:
                raise ValueError("持仓止损价必须低于现价；缺失/无效止损不得按零风险处理")
            total += Decimal(p.quantity) * (mark - stop)
        if not total.is_finite():
            raise ValueError("组合风险计算溢出")
        return total

    def revalue(self, *, instrument: str, side: str, quantity: int, price,
                stop_price, positions: Iterable[RiskPosition], account_equity,
                estimated_fee_rate="0.0003", slippage_rate="0.001",
                claimed_risk_amount=None) -> RevaluationResult:
        """Return a deterministic revaluation; reject incomplete or inconsistent inputs.

        BUY adds the new lot to portfolio stop-risk. SELL reduces only the explicitly
        sellable quantity; it never assumes a short position or releases more risk
        than the supplied holdings support. Costs remain charged on either side.
        """
        if not isinstance(instrument, str) or not instrument.strip():
            raise ValueError("证券代码无效")
        if side not in {"BUY", "SELL"}:
            raise ValueError("交易方向无效")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValueError("订单数量必须为正整数")
        px = _d(price, "订单价格", positive=True)
        stop = _d(stop_price, "订单止损价", positive=True)
        equity = _d(account_equity, "账户净资产", positive=True)
        fee_rate = _d(estimated_fee_rate, "手续费率", nonnegative=True)
        slip_rate = _d(slippage_rate, "滑点率", nonnegative=True)
        if stop >= px:
            raise ValueError("订单止损价必须低于订单价格")
        if (fee_rate + slip_rate) > Decimal("0.10"):
            raise ValueError("费用与滑点合计超过安全校验上限")
        rows = tuple(positions)
        before = self._portfolio_risk(rows)
        matched = [p for p in rows if p.instrument == instrument]
        if len(matched) > 1:
            raise ValueError("目标证券持仓重复")
        after_rows = list(rows)
        if side == "BUY":
            if matched:
                old = matched[0]
                # Existing and new lots may have different stops; aggregate risk directly.
                after_rows.remove(old)
                after_rows.append(RiskPosition(old.instrument, old.quantity, old.market_price,
                                                old.stop_price, old.sellable_quantity))
                after_rows.append(RiskPosition(f"{instrument}#new", quantity, px, stop, quantity))
            else:
                after_rows.append(RiskPosition(instrument, quantity, px, stop, quantity))
        else:
            if not matched or quantity > matched[0].sellable_quantity:
                raise ValueError("卖出数量超过已核验可卖持仓；拒绝推定释放风险")
            old = matched[0]
            after_rows.remove(old)
            remaining = old.quantity - quantity
            if remaining:
                after_rows.append(RiskPosition(old.instrument, remaining, old.market_price,
                                               old.stop_price, old.sellable_quantity - quantity))
        after = self._portfolio_risk(after_rows)
        costs = px * quantity * (fee_rate + slip_rate)
        # Positive marginal exposure plus costs; a SELL may reduce exposure but costs
        # remain positive. The result is not an instruction to release existing budget.
        charge = max(Decimal("0"), after - before) + costs
        claimed = None if claimed_risk_amount is None else _d(claimed_risk_amount, "调用方风险申报", nonnegative=True)
        matches = claimed is None or claimed == charge
        cfg = self.policy.config
        # This is a conservative per-order ceiling only; global/industry/ETF look-through
        # checks require authoritative portfolio metadata and are not inferred here.
        per_trade_cap = charge <= equity * Decimal(str(cfg.risk_per_trade))
        allowed = matches and per_trade_cap
        payload = {"instrument": instrument, "side": side, "quantity": quantity,
                   "price": str(px), "stop": str(stop), "before": str(before),
                   "after": str(after), "charge": str(charge), "costs": str(costs),
                   "policy": self.policy.policy_id, "version": self.policy.version,
                   "policy_sha256": self.policy.content_sha256, "account_equity": str(equity)}
        digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        reason = ("通过中央风险重估；仍需独立行情/账户数据认证及其他组合风险检查" if allowed
                  else "调用方申报与中央重估不一致" if not matches
                  else "增量风险费用超过单笔风险预算上限")
        return RevaluationResult(allowed, self.policy.policy_id, self.policy.version,
                                 self.policy.content_sha256, before, after, charge, costs,
                                 claimed, digest, reason)

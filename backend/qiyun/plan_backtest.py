"""Plan-driven daily OHLC backtest for research only.

Signals are built after a completed session and can only become active on the
next session. Limit entries require an intraday low/high touch. Stop/target
ambiguity is resolved conservatively (stop first). This module has no broker
or live-order integration.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from math import floor, isfinite
from pathlib import Path
from typing import Sequence
import tempfile

from .auction_backtest import (
    CALL_AUCTION_EVIDENCE,
    CHINA_TZ,
    SIMPLIFIED_DAILY_OPEN,
    AuctionFillEvidence,
    index_auction_evidence,
    require_auction_evidence,
    resolve_auction_fill,
)
from .backtest import FeeSchedule
from .exit_intent import ExitIntentStore, ORDER_BLOCKED, ORDER_FILLED, ORDER_PARTIAL
from .fees import FeeScheduleBook
from .ledger import Fill, PaperLedger, Side
from .models import RiskConfig
from .strategy import StrategyInputError, StrategyPlan, build_plan


@dataclass(frozen=True)
class PlanBar:
    code: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    source: str
    suspended: bool = False
    limit_up: bool = False
    limit_down: bool = False

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.source.strip():
            raise ValueError("证券代码和行情来源不能为空")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("K线时间必须带时区")
        values = (self.open, self.high, self.low, self.close)
        if any(not isfinite(x) or x <= 0 for x in values):
            raise ValueError("OHLC必须为有限正数")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("K线最高价与OHLC不一致")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("K线最低价与OHLC不一致")
        if self.suspended and (self.limit_up or self.limit_down):
            raise ValueError("停牌K线不能同时标记涨跌停")


@dataclass(frozen=True)
class PlanCorporateAction:
    """Point-in-time verified ex-date terms for raw-price plan backtests."""
    action_id: str
    code: str
    effective_date: date
    split_numerator: int
    split_denominator: int
    cash_dividend_per_share: float
    withholding_rate: float
    payable_date: date
    source: str

    def __post_init__(self) -> None:
        if any(not isinstance(value, str) or not value.strip()
               for value in (self.action_id, self.code, self.source)):
            raise ValueError("公司行为标识、证券代码和来源不能为空")
        if (type(self.effective_date) is not date or type(self.payable_date) is not date
                or self.payable_date < self.effective_date):
            raise ValueError("公司行为除权日或支付日无效")
        if (isinstance(self.split_numerator, bool) or not isinstance(self.split_numerator, int)
                or self.split_numerator <= 0
                or isinstance(self.split_denominator, bool)
                or not isinstance(self.split_denominator, int)
                or self.split_denominator <= 0):
            raise ValueError("送转股比例必须为正整数比率")
        if (isinstance(self.cash_dividend_per_share, bool)
                or not isinstance(self.cash_dividend_per_share, (int, float))
                or isinstance(self.withholding_rate, bool)
                or not isinstance(self.withholding_rate, (int, float))):
            raise ValueError("现金分红或代扣比例无效")
        dividend = float(self.cash_dividend_per_share)
        withholding = float(self.withholding_rate)
        if (not isfinite(dividend) or dividend < 0
                or not isfinite(withholding) or not 0 <= withholding <= 1):
            raise ValueError("现金分红或代扣比例无效")
        object.__setattr__(self, "cash_dividend_per_share", dividend)
        object.__setattr__(self, "withholding_rate", withholding)


def _scaled_plan(plan: StrategyPlan, factor: float) -> StrategyPlan:
    return replace(
        plan,
        reference_price=plan.reference_price * factor,
        atr14=plan.atr14 * factor,
        structural_low20=plan.structural_low20 * factor,
        structural_high60=plan.structural_high60 * factor,
        stop=plan.stop * factor,
        targets=tuple(value * factor for value in plan.targets),
        entries=tuple(replace(entry, price=entry.price * factor)
                      for entry in plan.entries),
    )


@dataclass(frozen=True)
class PlanBacktestReport:
    initial_cash: float
    final_asset: float
    net_return: float
    max_drawdown: float
    total_fees: float
    trades: tuple[Fill, ...]
    equity_curve: tuple[tuple[date, float], ...]
    rejected: tuple[tuple[str, int], ...]
    pending_entry: bool
    pending_exit: bool
    final_positions: tuple[tuple[str, int], ...]
    dividend_receivable: float = 0.0
    dividend_income: float = 0.0


@dataclass
class _PositionPlan:
    plan: StrategyPlan
    quantity: int
    bought_on: date
    remaining_by_target: list[int]
    reached_targets: set[int]
    stop_pending: bool = False


class PlanBacktester:
    """Single-security, long-only plan backtest with T+1 and OHLC triggers.

    The two actionable limit candidates are evaluated together; if both are
    touched, the lower-priced candidate is selected. Only one entry is allowed
    per flat-to-long cycle. Each filled position is split into three whole-lot
    target tranches, with rounding remainder assigned to the final tranche.
    """

    def __init__(
        self,
        initial_cash: float,
        fees: FeeSchedule | FeeScheduleBook,
        risk_config: RiskConfig | None = None,
        *,
        max_stop_pct: float = 0.10,
    ) -> None:
        if not isfinite(initial_cash) or initial_cash <= 0:
            raise ValueError("初始资金必须为有限正数")
        if not isinstance(fees, (FeeSchedule, FeeScheduleBook)):
            raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")
        if risk_config is None:
            risk_config = RiskConfig()
        if not isinstance(risk_config, RiskConfig):
            raise TypeError("risk_config必须为RiskConfig")
        if not isfinite(max_stop_pct) or not 0 < max_stop_pct <= 0.5:
            raise ValueError("max_stop_pct必须在(0, 0.5]范围内")
        self.initial_cash = float(initial_cash)
        self.fees = fees
        self.risk_config = risk_config
        self.max_stop_pct = float(max_stop_pct)

    def run(
        self,
        bars: Sequence[PlanBar],
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        corporate_actions: Sequence[PlanCorporateAction] = (),
        execution_model: str = SIMPLIFIED_DAILY_OPEN,
        auction_evidence: Sequence[AuctionFillEvidence] | None = None,
        session_specs: dict | None = None,
        exit_intent_database: str | Path | None = None,
    ) -> PlanBacktestReport:
        if not bars:
            raise ValueError("历史行情不能为空")
        if any(not isinstance(bar, PlanBar) for bar in bars):
            raise TypeError("PlanBacktester只接受包含完整OHLC的PlanBar")
        codes = {bar.code for bar in bars}
        if len(codes) != 1:
            raise ValueError("计划回测当前只接受单一证券")
        ordered = list(bars)
        if ordered != sorted(ordered, key=lambda b: b.timestamp):
            raise ValueError("行情必须按时间升序")
        if len({bar.timestamp for bar in ordered}) != len(ordered):
            raise ValueError("同一证券存在重复交易日K线")
        if len({bar.timestamp.date() for bar in ordered}) != len(ordered):
            raise ValueError("单证券每个交易日只能有一根日K")

        if start_date is not None and type(start_date) is not date:
            raise ValueError("start_date必须为date")
        if end_date is not None and type(end_date) is not date:
            raise ValueError("end_date必须为date")
        if start_date is not None and end_date is not None and start_date >= end_date:
            raise ValueError("必须满足start_date < end_date")

        code = ordered[0].code
        if any(not isinstance(action, PlanCorporateAction) for action in corporate_actions):
            raise TypeError("corporate_actions必须为PlanCorporateAction序列")
        action_ids = [action.action_id for action in corporate_actions]
        action_keys = [(action.code, action.effective_date) for action in corporate_actions]
        if len(set(action_ids)) != len(action_ids):
            raise ValueError("重复公司行为action_id")
        if len(set(action_keys)) != len(action_keys):
            raise ValueError("同一证券同一除权日存在重复公司行为")
        action_by_day: dict[date, PlanCorporateAction] = {}
        action_price_factors: dict[str, float] = {}
        for action in corporate_actions:
            if action.code != code:
                raise ValueError("单证券计划回测不接受其他证券的公司行为")
            matching = [i for i, bar in enumerate(ordered)
                        if bar.timestamp.date() == action.effective_date]
            if len(matching) != 1:
                raise ValueError("公司行为除权日必须存在唯一对应行情")
            index = matching[0]
            if index == 0:
                raise ValueError("公司行为缺少除权日前收盘价，拒绝推算复权因子")
            previous_close = ordered[index - 1].close
            if action.cash_dividend_per_share >= previous_close:
                raise ValueError("现金分红不得达到或超过除权日前收盘价")
            split_factor = action.split_denominator / action.split_numerator
            dividend_factor = ((previous_close - action.cash_dividend_per_share)
                               / previous_close)
            price_factor = split_factor * dividend_factor
            if not isfinite(price_factor) or price_factor <= 0:
                raise ValueError("公司行为历史价格调整因子无效")
            action_price_factors[action.action_id] = price_factor
            action_by_day[action.effective_date] = action
        if isinstance(self.fees, FeeScheduleBook):
            self.fees.validate_dates(bar.timestamp.date() for bar in ordered
                                     if (start_date is None or bar.timestamp.date() >= start_date)
                                     and (end_date is None or bar.timestamp.date() < end_date))
        if execution_model not in {SIMPLIFIED_DAILY_OPEN, CALL_AUCTION_EVIDENCE}:
            raise ValueError("execution_model必须为simplified_daily_open或call_auction_evidence")
        auction_index = index_auction_evidence(auction_evidence)
        if execution_model == SIMPLIFIED_DAILY_OPEN and auction_index:
            raise ValueError("简化开盘价模型不得混入集合竞价分配证据")
        if execution_model == CALL_AUCTION_EVIDENCE and not auction_index:
            raise ValueError("集合竞价模式必须提供逐订单分配证据，禁止用日线开盘价代替")
        owns_intent_db = exit_intent_database is None
        if owns_intent_db:
            handle = tempfile.NamedTemporaryFile(prefix="qiyun-plan-exit-", suffix=".sqlite", delete=False)
            handle.close()
            exit_intent_database = handle.name
        intent_store = ExitIntentStore(exit_intent_database)
        self.exit_intent_database = intent_store.database
        ledger = PaperLedger(self.initial_cash)
        trades: list[Fill] = []
        equity: list[tuple[date, float]] = []
        rejected: dict[str, int] = {}
        pending_candidates: tuple[tuple[float, str], ...] = ()
        pending_plan: StrategyPlan | None = None
        position: _PositionPlan | None = None
        marks: dict[str, float] = {}
        peak = self.initial_cash
        max_dd = 0.0
        total_fees = 0.0
        dividend_receivables: list[tuple[date, float]] = []
        dividend_income = 0.0
        fill_number = 0

        def reject(reason: str) -> None:
            rejected[reason] = rejected.get(reason, 0) + 1

        def execute(side: Side, quantity: int, price: float, bar: PlanBar, label: str) -> int:
            nonlocal total_fees, fill_number
            if quantity <= 0:
                return 0
            fill_number += 1
            fill_id = f"plan-{code}-{bar.timestamp.date().isoformat()}-{label}"
            fee_schedule = (self.fees.for_date(bar.timestamp.date())
                            if isinstance(self.fees, FeeScheduleBook) else self.fees)
            fill_quantity = quantity
            fill_source = bar.source
            executed_at = bar.timestamp
            if execution_model == CALL_AUCTION_EVIDENCE:
                evidence = require_auction_evidence(auction_index, fill_id, bar.timestamp.date())
                spec = None if session_specs is None else session_specs.get((code, bar.timestamp.date()))
                if spec is None:
                    raise ValueError("计划集合竞价模式缺少该证券和交易日的显式SessionSpec")
                signal_at = datetime.combine(
                    bar.timestamp.date() - timedelta(days=1), time(15, 0), tzinfo=CHINA_TZ,
                )
                auction_result = resolve_auction_fill(
                    order_id=fill_id, code=code, side=side, quantity=quantity,
                    signal_at=signal_at, session_date=bar.timestamp.date(),
                    evidence=evidence, spec=spec,
                )
                # Plan signals are generated from the prior completed session, so
                # the auction signal time must be strictly before uncrossing.
                if auction_result.filled_quantity == 0:
                    reject(auction_result.reason_code)
                    return 0
                fill_quantity = auction_result.filled_quantity
                execution_price = float(auction_result.fill_price)
                fill_source = f"auction:{auction_result.execution_phase.value}:{auction_result.execution_source}"
                executed_at = evidence.observation.uncrossed_at
            else:
                slip = fee_schedule.slippage_bps / 10000
                execution_price = price * (1 + slip if side == Side.BUY else 1 - slip)
            fee = fee_schedule.calculate(side, fill_quantity, execution_price)
            fill = Fill(fill_id, code, side, fill_quantity, execution_price, fee, executed_at, fill_source)
            if side == Side.SELL:
                intent_store.create_intent(
                    intent_id=fill_id, account_id="plan-backtest", instrument=code,
                    strategy_id="plan-backtest", exit_reason=label, quantity=quantity,
                    created_at=bar.timestamp, source_order_id=fill_id,
                    order_details={"label": label, "requested_quantity": quantity},
                )
                intent_store.submit_order(
                    intent_id=fill_id, order_id=f"{fill_id}:attempt", quantity=fill_quantity,
                    submitted_at=executed_at, session_date=bar.timestamp.date(), reason=label,
                )
            ledger.apply(fill)
            trades.append(fill)
            total_fees += fee
            if side == Side.SELL:
                remaining = quantity - fill_quantity
                intent_store.record_order_outcome(
                    order_id=f"{fill_id}:attempt",
                    status=ORDER_FILLED if remaining == 0 else ORDER_PARTIAL,
                    occurred_at=executed_at,
                    reason=label if remaining == 0 else f"{label}_partial",
                    filled_quantity=fill_quantity,
                )
                if remaining == 0:
                    intent_store.confirm_position_closed(
                        intent_id=fill_id, position_quantity=ledger.quantity(code),
                        occurred_at=executed_at, require_flat=label in {"stop", "deferred-stop"},
                    )
            return fill_quantity

        for index, bar in enumerate(ordered):
            day = bar.timestamp.date()
            # Earlier bars are warm-up only; each partition starts with a fresh
            # ledger. The end date is exclusive.
            if start_date is not None and day < start_date:
                continue
            if end_date is not None and day >= end_date:
                break
            if not bar.suspended:
                marks[code] = bar.close

            # Settle only verified dividend receivables on/after their payable date.
            matured = [amount for payable, amount in dividend_receivables if payable <= day]
            if matured:
                ledger.cash += sum(matured)
                dividend_receivables = [
                    (payable, amount) for payable, amount in dividend_receivables
                    if payable > day
                ]

            action = action_by_day.get(day)
            if action is not None:
                eligible_lots = [
                    lot for lot in ledger.lots
                    if lot.code == code and lot.bought_on < action.effective_date
                ]
                eligible_quantity = sum(lot.quantity for lot in eligible_lots)
                if eligible_quantity and action.cash_dividend_per_share:
                    gross = eligible_quantity * action.cash_dividend_per_share
                    net = gross * (1.0 - action.withholding_rate)
                    if not isfinite(net) or net < 0:
                        raise ValueError("公司行为股利应收金额无效")
                    if action.payable_date <= day:
                        ledger.cash += net
                    else:
                        dividend_receivables.append((action.payable_date, net))
                    dividend_income += net

                ratio_num, ratio_den = action.split_numerator, action.split_denominator
                for lot in eligible_lots:
                    scaled_quantity = lot.quantity * ratio_num
                    if scaled_quantity % ratio_den:
                        raise ValueError("送转后产生碎股，缺少经验证的现金结算规则")
                    lot.quantity = scaled_quantity // ratio_den
                    lot.unit_cost *= ratio_den / ratio_num
                    if (lot.quantity <= 0 or not isfinite(lot.unit_cost)
                            or lot.unit_cost <= 0):
                        raise ValueError("公司行为调整后的持仓或成本无效")
                price_factor = action_price_factors[action.action_id]
                if position is not None:
                    scaled_position = position.quantity * ratio_num
                    scaled_tranches = [
                        qty * ratio_num for qty in position.remaining_by_target
                    ]
                    if (scaled_position % ratio_den
                            or any(qty % ratio_den for qty in scaled_tranches)):
                        raise ValueError("送转后策略持仓分段产生碎股，拒绝模拟")
                    position.quantity = scaled_position // ratio_den
                    position.remaining_by_target = [
                        qty // ratio_den for qty in scaled_tranches
                    ]
                    position.plan = _scaled_plan(position.plan, price_factor)
                if pending_plan is not None:
                    pending_plan = _scaled_plan(pending_plan, price_factor)
                    pending_candidates = tuple(
                        (price * price_factor, name)
                        for price, name in pending_candidates
                    )

            # A previously triggered stop has priority and exits at the next
            # available session's open, respecting T+1 and limit-down blocks.
            if position is not None and position.stop_pending:
                if day <= position.bought_on:
                    reject("t_plus_one_stop_pending")
                elif bar.suspended:
                    reject("suspended_stop_pending")
                elif bar.limit_down:
                    reject("limit_down_stop_pending")
                else:
                    qty = ledger.sellable_quantity(code, day)
                    if qty:
                        price = bar.open  # stop-market retry fills at the next available open
                        filled = execute(Side.SELL, qty, price, bar, "deferred-stop")
                        if filled and ledger.quantity(code) == 0:
                            position = None
                    else:
                        position.stop_pending = True
                        reject("stop_exit_blocked")

            # Process a limit entry created from the prior completed bar.
            if position is None and pending_plan is not None and pending_candidates:
                if bar.suspended:
                    reject("suspended_entry")
                elif bar.limit_up:
                    reject("limit_up_entry")
                else:
                    touched = [
                        (price, name) for price, name in pending_candidates
                        if bar.low <= price
                    ]
                    if touched:
                        # If both limits are crossed, choose the lower price;
                        # this avoids granting the backtest the better fill.
                        entry_price, entry_name = min(touched, key=lambda item: item[0])
                        stop = pending_plan.stop
                        stop_distance = (entry_price - stop) / entry_price
                        if not 0 < stop_distance < 1:
                            reject("invalid_plan_stop")
                        else:
                            # Re-entry budgets compound on current account equity,
                            # not the original starting balance. Receivables count
                            # toward equity but remain excluded from cash affordability.
                            risk_basis = ledger.cash + sum(
                                amount for _, amount in dividend_receivables
                            )
                            risk_cash = risk_basis * self.risk_config.risk_per_trade
                            name_cash = risk_basis * self.risk_config.max_single_name
                            exposure_cash = risk_basis * self.risk_config.max_total_exposure
                            per_share_risk = entry_price * stop_distance
                            shares = floor(min(
                                risk_cash / per_share_risk,
                                name_cash / entry_price,
                                exposure_cash / entry_price,
                            ) / self.risk_config.lot_size) * self.risk_config.lot_size
                            # Include actual minimum commission and adverse slippage.
                            while shares >= self.risk_config.lot_size:
                                fee_schedule = (self.fees.for_date(day)
                                            if isinstance(self.fees, FeeScheduleBook) else self.fees)
                                slipped = entry_price * (1 + fee_schedule.slippage_bps / 10000)
                                cost = shares * slipped + fee_schedule.calculate(Side.BUY, shares, slipped)
                                if cost <= ledger.cash:
                                    break
                                shares -= self.risk_config.lot_size
                            if shares < self.risk_config.lot_size:
                                reject("insufficient_cash_for_risk_size")
                            else:
                                # A buy limit may receive price improvement on a
                                # downward opening gap; never fill above its limit.
                                fill_price = min(bar.open, entry_price)
                                if fill_price <= stop:
                                    # An opening gap through the structural stop
                                    # invalidates the entry; do not buy below stop.
                                    reject("entry_gap_below_stop")
                                else:
                                    execute(Side.BUY, shares, fill_price, bar, entry_name)
                                    lots = shares // self.risk_config.lot_size
                                    first = (lots + 2) // 3
                                    second = (lots - first + 1) // 2
                                    third = lots - first - second
                                    tranches = [
                                        first * self.risk_config.lot_size,
                                        second * self.risk_config.lot_size,
                                        third * self.risk_config.lot_size,
                                    ]
                                    position = _PositionPlan(
                                        pending_plan, shares, day, tranches, set()
                                    )
                        pending_candidates = ()
                        pending_plan = None
                # A-share limit orders are modeled as session orders: any
                # unfilled/blocked entry expires after this one eligible session.
                # A fresh plan may be generated from today's completed bar below.
                if position is None:
                    pending_candidates = ()
                    pending_plan = None

            # Manage an existing position. Stop wins if the same daily bar also
            # reaches one or more profit targets; daily OHLC cannot reveal order.
            if position is not None:
                stop_hit = bar.low <= position.plan.stop
                target_hits = [
                    i for i, target in enumerate(position.plan.targets)
                    if bar.high >= target and position.remaining_by_target[i] > 0
                ]
                if stop_hit:
                    if day <= position.bought_on:
                        position.stop_pending = True
                        reject("t_plus_one_stop_triggered")
                    elif bar.suspended or bar.limit_down:
                        position.stop_pending = True
                        reject("stop_exit_blocked")
                    else:
                        qty = ledger.sellable_quantity(code, day)
                        if qty:
                            price = min(bar.open, position.plan.stop)
                            filled = execute(Side.SELL, qty, price, bar, "stop")
                            if filled and ledger.quantity(code) == 0:
                                position = None
                        else:
                            position.stop_pending = True
                            reject("stop_exit_blocked")
                elif position is not None:
                    for target_index in target_hits:
                        if day <= position.bought_on:
                            position.reached_targets.add(target_index)
                            reject("t_plus_one_target_deferred")
                            continue
                        if bar.suspended or bar.limit_down:
                            position.reached_targets.add(target_index)
                            reject("target_exit_blocked")
                            continue
                        qty = position.remaining_by_target[target_index]
                        qty = min(qty, ledger.sellable_quantity(code, day))
                        if qty:
                            target = position.plan.targets[target_index]
                            price = max(bar.open, target)
                            filled = execute(Side.SELL, qty, price, bar, f"target-{target_index + 1}")
                            position.remaining_by_target[target_index] -= filled
                            position.quantity -= filled
                        else:
                            position.reached_targets.add(target_index)
                            reject("target_exit_blocked")
                    # Retry a target deferred by T+1/market constraints only
                    # when the next session still trades at or above that level.
                    if position is not None:
                        for target_index in sorted(position.reached_targets):
                            qty = position.remaining_by_target[target_index]
                            target = position.plan.targets[target_index]
                            if (qty and day > position.bought_on and not bar.suspended
                                    and not bar.limit_down and bar.high >= target):
                                filled = execute(Side.SELL, qty, max(bar.open, target), bar,
                                        f"deferred-target-{target_index + 1}")
                                position.remaining_by_target[target_index] -= filled
                                position.quantity -= filled
                        if all(qty == 0 for qty in position.remaining_by_target):
                            position = None

            # Generate a plan only after this session is complete. It is eligible
            # on the next session, never on the bar used to calculate it.
            if position is None and pending_plan is None and index >= 60:
                history = []
                for item in ordered[:index + 1]:
                    adjusted = {"open": item.open, "high": item.high, "low": item.low,
                                "close": item.close, "volume": 0}
                    item_day = item.timestamp.date()
                    for known_action in corporate_actions:
                        if item_day < known_action.effective_date <= day:
                            factor = action_price_factors[known_action.action_id]
                            for field in ("open", "high", "low", "close"):
                                adjusted[field] *= factor
                    history.append(adjusted)
                try:
                    plan = build_plan(code, history, bar.close, self.max_stop_pct)
                except StrategyInputError:
                    reject("plan_unavailable")
                else:
                    candidates = tuple(
                        (entry.price, entry.name)
                        for entry in plan.entries
                        if entry.kind == "limit" and entry.actionable and entry.price > plan.stop
                    )
                    if candidates:
                        pending_plan = plan
                        pending_candidates = candidates

            if position is not None and not bar.suspended:
                asset = ledger.snapshot({code: bar.close}).total_asset
            elif position is not None:
                asset = ledger.snapshot({code: marks[code]}).total_asset
            else:
                asset = ledger.cash
            asset += sum(amount for _, amount in dividend_receivables)
            equity.append((day, asset))
            peak = max(peak, asset)
            max_dd = max(max_dd, (peak - asset) / peak if peak else 0.0)

        held = ledger.quantity(code)
        final_asset = ledger.snapshot({code: marks[code]}).total_asset if held else ledger.cash
        outstanding_dividends = sum(amount for _, amount in dividend_receivables)
        final_asset += outstanding_dividends
        if owns_intent_db:
            Path(intent_store.database).unlink(missing_ok=True)
            Path(str(intent_store.database) + "-wal").unlink(missing_ok=True)
            Path(str(intent_store.database) + "-shm").unlink(missing_ok=True)
        return PlanBacktestReport(
            self.initial_cash, final_asset, final_asset / self.initial_cash - 1,
            max_dd, total_fees, tuple(trades), tuple(equity),
            tuple(sorted(rejected.items())), bool(pending_plan), bool(position),
            ((code, held),) if held else (),
            outstanding_dividends, dividend_income,
        )



@dataclass(frozen=True)
class PlanWalkForwardResult:
    train: PlanBacktestReport
    validation: PlanBacktestReport
    test: PlanBacktestReport


def run_plan_walk_forward(
    bars: Sequence[PlanBar],
    *,
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule | FeeScheduleBook,
    risk_config: RiskConfig | None = None,
    max_stop_pct: float = 0.10,
    corporate_actions: Sequence[PlanCorporateAction] = (),
) -> PlanWalkForwardResult:
    """Run independent train/validation/test ledgers with historical warm-up.

    Date ranges are left-closed/right-open. Each segment may use all completed
    OHLC history before its start to build a plan, but it starts with fresh cash
    and no inherited position. A plan built on the segment's first bar can only
    fill from the following session.
    """
    if not bars:
        raise ValueError("历史行情不能为空")
    if any(type(value) is not date for value in (train_end, validation_end, test_end)):
        raise ValueError("分段边界必须为date")
    if not train_end < validation_end < test_end:
        raise ValueError("必须满足train_end < validation_end < test_end")
    dates = [bar.timestamp.date() for bar in bars]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise ValueError("行情日期必须严格递增且不得重复")
    first_date, last_date = dates[0], dates[-1]
    if not first_date < train_end < validation_end < test_end <= last_date:
        raise ValueError("行情必须覆盖训练、验证和测试区间边界")

    engine = PlanBacktester(
        initial_cash, fees, risk_config, max_stop_pct=max_stop_pct
    )
    return PlanWalkForwardResult(
        train=engine.run(bars, start_date=first_date, end_date=train_end,
                         corporate_actions=corporate_actions),
        validation=engine.run(bars, start_date=train_end, end_date=validation_end,
                              corporate_actions=corporate_actions),
        test=engine.run(bars, start_date=validation_end, end_date=test_end,
                        corporate_actions=corporate_actions),
    )

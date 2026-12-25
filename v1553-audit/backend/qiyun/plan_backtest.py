"""Plan-driven daily OHLC backtest for research only.

Signals are built after a completed session and can only become active on the
next session. Limit entries require an intraday low/high touch. Stop/target
ambiguity is resolved conservatively (stop first). This module has no broker
or live-order integration.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from math import floor, isfinite
from typing import Sequence

from .backtest import FeeSchedule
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
        fees: FeeSchedule,
        risk_config: RiskConfig | None = None,
        *,
        max_stop_pct: float = 0.10,
    ) -> None:
        if not isfinite(initial_cash) or initial_cash <= 0:
            raise ValueError("初始资金必须为有限正数")
        if not isinstance(fees, FeeSchedule):
            raise TypeError("fees必须为FeeSchedule")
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
        fill_number = 0

        def reject(reason: str) -> None:
            rejected[reason] = rejected.get(reason, 0) + 1

        def execute(side: Side, quantity: int, price: float, bar: PlanBar, label: str) -> None:
            nonlocal total_fees, fill_number
            if quantity <= 0:
                return
            slip = self.fees.slippage_bps / 10000
            execution_price = price * (1 + slip if side == Side.BUY else 1 - slip)
            fee = self.fees.calculate(side, quantity, execution_price)
            fill_number += 1
            fill = Fill(
                f"plan-{code}-{bar.timestamp.date().isoformat()}-{fill_number}-{label}",
                code, side, quantity, execution_price, fee, bar.timestamp, bar.source,
            )
            ledger.apply(fill)
            trades.append(fill)
            total_fees += fee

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
                        execute(Side.SELL, qty, price, bar, "deferred-stop")
                        position = None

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
                            risk_cash = self.initial_cash * self.risk_config.risk_per_trade
                            name_cash = self.initial_cash * self.risk_config.max_single_name
                            exposure_cash = self.initial_cash * self.risk_config.max_total_exposure
                            per_share_risk = entry_price * stop_distance
                            shares = floor(min(
                                risk_cash / per_share_risk,
                                name_cash / entry_price,
                                exposure_cash / entry_price,
                            ) / self.risk_config.lot_size) * self.risk_config.lot_size
                            # Include actual minimum commission and adverse slippage.
                            while shares >= self.risk_config.lot_size:
                                slipped = entry_price * (1 + self.fees.slippage_bps / 10000)
                                cost = shares * slipped + self.fees.calculate(Side.BUY, shares, slipped)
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
                            execute(Side.SELL, qty, price, bar, "stop")
                            position = None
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
                            execute(Side.SELL, qty, price, bar, f"target-{target_index + 1}")
                            position.remaining_by_target[target_index] = 0
                    # Retry a target deferred by T+1/market constraints only
                    # when the next session still trades at or above that level.
                    if position is not None:
                        for target_index in sorted(position.reached_targets):
                            qty = position.remaining_by_target[target_index]
                            target = position.plan.targets[target_index]
                            if (qty and day > position.bought_on and not bar.suspended
                                    and not bar.limit_down and bar.high >= target):
                                execute(Side.SELL, qty, max(bar.open, target), bar,
                                        f"deferred-target-{target_index + 1}")
                                position.remaining_by_target[target_index] = 0
                        if all(qty == 0 for qty in position.remaining_by_target):
                            position = None

            # Generate a plan only after this session is complete. It is eligible
            # on the next session, never on the bar used to calculate it.
            if position is None and pending_plan is None and index >= 60:
                history = [
                    {"open": item.open, "high": item.high, "low": item.low,
                     "close": item.close, "volume": 0}
                    for item in ordered[:index + 1]
                ]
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
            equity.append((day, asset))
            peak = max(peak, asset)
            max_dd = max(max_dd, (peak - asset) / peak if peak else 0.0)

        held = ledger.quantity(code)
        final_asset = ledger.snapshot({code: marks[code]}).total_asset if held else ledger.cash
        return PlanBacktestReport(
            self.initial_cash, final_asset, final_asset / self.initial_cash - 1,
            max_dd, total_fees, tuple(trades), tuple(equity),
            tuple(sorted(rejected.items())), bool(pending_plan), bool(position),
            ((code, held),) if held else (),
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
    fees: FeeSchedule,
    risk_config: RiskConfig | None = None,
    max_stop_pct: float = 0.10,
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
        train=engine.run(bars, start_date=first_date, end_date=train_end),
        validation=engine.run(bars, start_date=train_end, end_date=validation_end),
        test=engine.run(bars, start_date=validation_end, end_date=test_end),
    )

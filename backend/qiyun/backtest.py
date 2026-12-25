"""Event-driven, research-only A-share backtest primitives.

Daily-bar contract: a signal generated from a session's completed bar can only
fill at the next available session's open. Exchange limit/suspension flags and
all fees are explicit inputs. This module never connects to a broker and is
not production execution code.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
import json
from math import isfinite
from pathlib import Path
from typing import Iterable

from .ledger import Fill, PaperLedger, Side


@dataclass(frozen=True)
class HistoricalBar:
    code: str
    timestamp: datetime  # timestamp of completed daily bar
    open: float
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
        if not isfinite(self.open) or not isfinite(self.close) or self.open <= 0 or self.close <= 0:
            raise ValueError("开盘价和收盘价必须为有限正数")
        if self.suspended and (self.limit_up or self.limit_down):
            raise ValueError("停牌K线不能同时标记涨跌停成交状态")


@dataclass(frozen=True)
class BacktestOrder:
    order_id: str
    code: str
    side: Side
    quantity: int
    signal_at: datetime
    source: str

    def __post_init__(self) -> None:
        if not self.order_id.strip() or not self.code.strip() or not self.source.strip():
            raise ValueError("订单标识、证券代码和来源不能为空")
        if not isinstance(self.side, Side):
            raise ValueError("订单方向必须使用Side枚举")
        if self.quantity <= 0 or self.quantity % 100:
            raise ValueError("回测订单必须为正数且是100股整数倍")
        if self.signal_at.tzinfo is None or self.signal_at.utcoffset() is None:
            raise ValueError("信号时间必须带时区")


@dataclass(frozen=True)
class FeeSchedule:
    commission_rate: float
    minimum_commission: float
    sell_tax_rate: float
    transfer_rate: float
    slippage_bps: float = 0.0  # adverse execution slippage in basis points

    def __post_init__(self) -> None:
        vals = (self.commission_rate, self.minimum_commission, self.sell_tax_rate,
                self.transfer_rate, self.slippage_bps)
        if any(isinstance(x, bool) or not isinstance(x, (int, float))
               or not isfinite(x) or x < 0 for x in vals):
            raise ValueError("费用与滑点参数必须显式提供有限非负数")
        if self.slippage_bps >= 10000:
            raise ValueError("滑点基点必须小于10000")

    def calculate(self, side: Side, quantity: int, price: float) -> float:
        if not isinstance(side, Side) or quantity <= 0 or not isfinite(price) or price <= 0:
            raise ValueError("费用计算的方向、数量或价格无效")
        gross = quantity * price
        commission = max(self.minimum_commission, gross * self.commission_rate)
        tax = gross * self.sell_tax_rate if side == Side.SELL else 0.0
        return commission + tax + gross * self.transfer_rate


@dataclass(frozen=True)
class BacktestCorporateAction:
    """Verified ex-date terms for a research backtest; no live posting authority."""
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
        if (not isinstance(self.action_id, str) or not self.action_id.strip()
                or not isinstance(self.code, str) or not self.code.strip()
                or not isinstance(self.source, str) or not self.source.strip()):
            raise ValueError("公司行为标识、证券代码和来源不能为空")
        if (type(self.effective_date) is not date
                or type(self.payable_date) is not date
                or self.payable_date < self.effective_date):
            raise ValueError("公司行为effective date或payable date无效")
        if (isinstance(self.split_numerator, bool) or not isinstance(self.split_numerator, int)
                or self.split_numerator <= 0
                or isinstance(self.split_denominator, bool) or not isinstance(self.split_denominator, int)
                or self.split_denominator <= 0):
            raise ValueError("送转股比例必须为正整数比率")
        if (isinstance(self.cash_dividend_per_share, bool)
                or not isinstance(self.cash_dividend_per_share, (int, float))
                or isinstance(self.withholding_rate, bool)
                or not isinstance(self.withholding_rate, (int, float))):
            raise ValueError("现金分红或代扣比例无效")
        try:
            dividend = float(self.cash_dividend_per_share)
            withholding = float(self.withholding_rate)
        except (OverflowError, TypeError, ValueError):
            raise ValueError("现金分红或代扣比例无效") from None
        if (not isfinite(dividend) or dividend < 0
                or not isfinite(withholding) or not 0 <= withholding <= 1):
            raise ValueError("现金分红或代扣比例无效")
        object.__setattr__(self, "cash_dividend_per_share", dividend)
        object.__setattr__(self, "withholding_rate", withholding)


@dataclass(frozen=True)
class _DatedFeeSchedule:
    effective_from: date
    effective_to: date | None
    fees: FeeSchedule


@dataclass(frozen=True)
class FeeScheduleBook:
    """Effective-dated fee schedules. Missing/overlapping coverage is an error."""

    schedules: tuple[_DatedFeeSchedule, ...]

    @classmethod
    def from_json(cls, path: str | Path) -> "FeeScheduleBook":
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("费用配置文件无法读取或不是有效JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("schedules"), list):
            raise ValueError("费用配置必须包含schedules数组")
        if not payload["schedules"]:
            raise ValueError("费用配置schedules不得为空")

        dated: list[_DatedFeeSchedule] = []
        required = (
            "effective_from", "effective_to", "commission_rate",
            "minimum_commission_cny", "stamp_duty_sell_rate",
            "transfer_fee_rate", "slippage_bps",
        )
        for index, item in enumerate(payload["schedules"]):
            if not isinstance(item, dict):
                raise ValueError(f"费用配置第{index + 1}项必须是对象")
            for field in required:
                if field not in item:
                    raise ValueError(f"费用配置缺少必填字段: {field}")
            try:
                start = date.fromisoformat(item["effective_from"])
                end = (date.fromisoformat(item["effective_to"])
                       if item["effective_to"] is not None else None)
            except (TypeError, ValueError):
                raise ValueError("费用生效日期必须使用YYYY-MM-DD") from None
            if end is not None and end < start:
                raise ValueError("费用生效日期范围无效")
            try:
                numeric_fields = (
                    ("commission_rate", "commission_rate"),
                    ("minimum_commission", "minimum_commission_cny"),
                    ("sell_tax_rate", "stamp_duty_sell_rate"),
                    ("transfer_rate", "transfer_fee_rate"),
                    ("slippage_bps", "slippage_bps"),
                )
                if any(isinstance(item[key], bool) for _, key in numeric_fields):
                    raise ValueError("boolean fee value")
                values = {field: float(item[key]) for field, key in numeric_fields}
            except (TypeError, ValueError, OverflowError):
                raise ValueError("费用配置数值无效") from None
            fees = FeeSchedule(**values)
            dated.append(_DatedFeeSchedule(start, end, fees))

        dated.sort(key=lambda item: item.effective_from)
        for previous, current in zip(dated, dated[1:]):
            if previous.effective_to is None or current.effective_from <= previous.effective_to:
                raise ValueError("fee schedule periods overlap")
        return cls(tuple(dated))

    def for_date(self, on_date: date) -> FeeSchedule:
        if type(on_date) is not date:
            raise ValueError("费用查询日期必须是date")
        matches = [
            item.fees for item in self.schedules
            if item.effective_from <= on_date
            and (item.effective_to is None or on_date <= item.effective_to)
        ]
        if len(matches) != 1:
            raise ValueError(f"日期{on_date.isoformat()}没有生效费率")
        return matches[0]

    def validate_dates(self, dates: Iterable[date]) -> None:
        """Validate complete fee coverage for every supplied session date."""
        for day in dates:
            self.for_date(day)


@dataclass(frozen=True)
class BacktestTrade:
    order_id: str
    code: str
    side: Side
    quantity: int
    price: float
    fees: float
    executed_at: datetime


@dataclass(frozen=True)
class BacktestReport:
    """Daily-bar research report with realized exit-tranche accounting.

    closed_trade_count and win_rate count fully matched sell fills; each partial
    exit is a separate realized tranche. realized_pnl includes net cash-dividend
    entitlements earned by the shares sold in that tranche, regardless of whether
    the issuer payable date has occurred. Entitlements on shares still held remain
    in portfolio equity/receivables, not realized exit statistics.
    """
    initial_cash: float
    final_asset: float
    net_return: float
    trade_count: int
    win_rate: float
    profit_factor: float
    max_drawdown: float
    total_fees: float
    total_slippage_cost: float
    rejected_orders: dict[str, int]
    equity_curve: tuple[tuple[date, float], ...]
    trades: tuple[BacktestTrade, ...]
    closed_trade_count: int
    realized_pnl: float


@dataclass
class EventBacktester:
    initial_cash: float
    fees: FeeSchedule | FeeScheduleBook

    def run(
        self, bars: Iterable[HistoricalBar], orders: Iterable[BacktestOrder],
        corporate_actions: Iterable[BacktestCorporateAction] = (),
    ) -> BacktestReport:
        bars = sorted(bars, key=lambda b: (b.timestamp, b.code))
        orders = list(orders)
        corporate_actions = list(corporate_actions)
        if not bars:
            raise ValueError("历史行情不能为空")
        if not isfinite(self.initial_cash) or self.initial_cash <= 0:
            raise ValueError("初始资金必须为有限正数")
        if not isinstance(self.fees, (FeeSchedule, FeeScheduleBook)):
            raise ValueError("回测必须提供明确的FeeSchedule或FeeScheduleBook")
        if isinstance(self.fees, FeeScheduleBook):
            self.fees.validate_dates(bar.timestamp.date() for bar in bars)
        if any(not isinstance(action, BacktestCorporateAction) for action in corporate_actions):
            raise ValueError("公司行为必须使用BacktestCorporateAction")
        action_ids = [action.action_id for action in corporate_actions]
        action_sessions = [(action.code, action.effective_date) for action in corporate_actions]
        if len(set(action_ids)) != len(action_ids):
            raise ValueError("duplicate corporate action id")
        if len(set(action_sessions)) != len(action_sessions):
            raise ValueError("同一证券同一除权日存在重复公司行为，拒绝猜测事件顺序")
        bar_keys = [(b.code, b.timestamp) for b in bars]
        if len(set(bar_keys)) != len(bar_keys):
            raise ValueError("同一证券同一时间存在重复K线")
        order_ids = [o.order_id for o in orders]
        if len(set(order_ids)) != len(order_ids):
            raise ValueError("重复订单ID，拒绝回测")

        # This version is deliberately a daily-bar engine. A signal made during
        # or after session D cannot fill at D's open, even if its timestamp is
        # earlier than the bar's close timestamp.
        schedule: dict[tuple[str, datetime], list[BacktestOrder]] = {}
        rejected: dict[str, int] = {}
        pending_sells: dict[str, list[BacktestOrder]] = {}

        def reject(reason: str, count: int = 1) -> None:
            rejected[reason] = rejected.get(reason, 0) + count

        codes = {b.code for b in bars}
        for order in orders:
            if order.code not in codes:
                reject("no_market_data")
                continue
            candidates = [b for b in bars if b.code == order.code and b.timestamp.date() > order.signal_at.date()]
            if not candidates:
                reject("no_future_session")
                continue
            first = min(candidates, key=lambda b: b.timestamp)
            schedule.setdefault((first.code, first.timestamp), []).append(order)

        ledger = PaperLedger(self.initial_cash)
        trades: list[BacktestTrade] = []
        equity: list[tuple[date, float]] = []
        marks: dict[str, float] = {}
        peak = self.initial_cash
        max_dd = 0.0
        total_fees = 0.0
        total_slippage_cost = 0.0

        # Process every symbol's bars for a date before recording daily equity.
        by_day: dict[date, list[HistoricalBar]] = {}
        for bar in bars:
            by_day.setdefault(bar.timestamp.date(), []).append(bar)

        action_schedule: dict[date, list[BacktestCorporateAction]] = {}
        for action in corporate_actions:
            if action.code not in codes:
                raise ValueError("公司行为证券缺少历史行情")
            if not any(bar.code == action.code and bar.timestamp.date() == action.effective_date
                       for bar in bars):
                raise ValueError("corporate action effective date缺少该证券的交易日行情")
            action_schedule.setdefault(action.effective_date, []).append(action)
        for actions_on_day in action_schedule.values():
            actions_on_day.sort(key=lambda item: (item.code, item.action_id))

        def adjust_pending_order(order: BacktestOrder, action: BacktestCorporateAction) -> BacktestOrder:
            if order.code != action.code or order.signal_at.date() >= action.effective_date:
                return order
            scaled = order.quantity * action.split_numerator
            if scaled % action.split_denominator:
                raise ValueError("公司行为导致待执行订单产生碎股，拒绝猜测取整规则")
            quantity = scaled // action.split_denominator
            if quantity <= 0 or quantity > 2**31 - 1 or quantity % 100:
                raise ValueError("公司行为调整后的待执行订单数量不符合整手或数量边界")
            return replace(order, quantity=quantity)

        dividend_receivables: list[tuple[date, float]] = []
        for session_date in sorted(by_day):
            for action in action_schedule.get(session_date, []):
                eligible_lots = [
                    lot for lot in ledger.lots
                    if lot.code == action.code and lot.bought_on < action.effective_date
                ]
                eligible_quantity = sum(lot.quantity for lot in eligible_lots)
                if eligible_quantity and action.cash_dividend_per_share:
                    gross = eligible_quantity * action.cash_dividend_per_share
                    net = gross * (1.0 - action.withholding_rate)
                    if not isfinite(gross) or not isfinite(net) or net < 0:
                        raise ValueError("公司行为现金分红计算结果无效")
                    dividend_receivables.append((action.payable_date, net))
                for lot in eligible_lots:
                    scaled = lot.quantity * action.split_numerator
                    if scaled % action.split_denominator:
                        raise ValueError("fractional post-action shares require verified cash-in-lieu policy")
                    new_quantity = scaled // action.split_denominator
                    if new_quantity <= 0 or new_quantity > 2**31 - 1:
                        raise ValueError("公司行为调整后的持仓数量超出支持范围")
                    new_unit_cost = lot.unit_cost * action.split_denominator / action.split_numerator
                    if not isfinite(new_unit_cost) or new_unit_cost <= 0:
                        raise ValueError("公司行为调整后的单位成本无效")
                    lot.quantity = new_quantity
                    lot.unit_cost = new_unit_cost

                for key, scheduled_orders in list(schedule.items()):
                    if key[0] == action.code and key[1].date() >= action.effective_date:
                        schedule[key] = [adjust_pending_order(order, action) for order in scheduled_orders]
                if action.code in pending_sells:
                    pending_sells[action.code] = [
                        adjust_pending_order(order, action)
                        for order in pending_sells[action.code]
                    ]

            due_dividends = sum(amount for payable_date, amount in dividend_receivables
                                if payable_date <= session_date)
            if not isfinite(due_dividends) or due_dividends < 0:
                raise ValueError("应付股息结算金额无效")
            if due_dividends:
                ledger.cash += due_dividends
                if not isfinite(ledger.cash):
                    raise ValueError("股息入账后现金无效")
                dividend_receivables = [
                    (payable_date, amount) for payable_date, amount in dividend_receivables
                    if payable_date > session_date
                ]

            for bar in by_day[session_date]:
                if not bar.suspended:
                    marks[bar.code] = bar.close
                due_orders = list(schedule.get((bar.code, bar.timestamp), []))
                due_orders.extend(pending_sells.pop(bar.code, []))
                # Apply all same-session buys before sells. Otherwise a sell
                # scheduled on the same bar can be processed first, see no
                # position, and be dropped as insufficient_sellable before
                # the buy creates a T+1-blocked position. This makes replay
                # independent of caller order while preserving T+1.
                due_orders.sort(key=lambda item: (0 if item.side == Side.BUY else 1, item.order_id))
                retry_sells: list[BacktestOrder] = []
                for order in due_orders:
                    if bar.suspended:
                        reject("suspended")
                        if order.side == Side.SELL:
                            retry_sells.append(order)
                        continue
                    if order.side == Side.BUY and bar.limit_up:
                        reject("limit_up_buy_blocked")
                        continue
                    if order.side == Side.SELL and bar.limit_down:
                        reject("limit_down_sell_blocked")
                        retry_sells.append(order)
                        continue
                    if order.side == Side.SELL:
                        held_quantity = ledger.quantity(order.code)
                        sellable_quantity = ledger.sellable_quantity(
                            order.code, bar.timestamp.date()
                        )
                        if order.quantity > held_quantity:
                            # A request larger than the actual position is a
                            # terminal quantity mismatch, not a T+1 wait. Do
                            # not keep retrying an impossible oversell.
                            reject("insufficient_position")
                            continue
                        if order.quantity > sellable_quantity:
                            reject("t_plus_one")
                            retry_sells.append(order)
                            continue
                    fee_schedule = (self.fees.for_date(bar.timestamp.date())
                                    if isinstance(self.fees, FeeScheduleBook) else self.fees)
                    slip = fee_schedule.slippage_bps / 10000
                    fill_price = bar.open * (1 + slip if order.side == Side.BUY else 1 - slip)
                    fee = fee_schedule.calculate(order.side, order.quantity, fill_price)
                    fill = Fill(order.order_id, order.code, order.side, order.quantity,
                                fill_price, fee, bar.timestamp, bar.source)
                    try:
                        ledger.apply(fill)
                    except ValueError as exc:
                        msg = str(exc)
                        reason = ("t_plus_one" if "T+1" in msg else
                                  "insufficient_cash" if "现金不足" in msg else
                                  "insufficient_sellable")
                        reject(reason)
                        if order.side == Side.SELL and reason == "t_plus_one":
                            retry_sells.append(order)
                        continue
                    total_fees += fee
                    total_slippage_cost += order.quantity * abs(fill_price - bar.open)
                    trades.append(BacktestTrade(order.order_id, order.code, order.side,
                                                order.quantity, fill_price, fee, bar.timestamp))
                if retry_sells:
                    pending_sells.setdefault(bar.code, []).extend(retry_sells)

            held = {lot.code for lot in ledger.lots}
            if held:
                # A suspended holding retains its last valid close; a never-priced
                # holding is impossible because fills require an observed bar.
                asset = ledger.snapshot({c: marks[c] for c in held}).total_asset
            else:
                asset = ledger.cash
            asset += sum(amount for _, amount in dividend_receivables)
            equity.append((session_date, asset))
            peak = max(peak, asset)
            max_dd = max(max_dd, (peak - asset) / peak if peak else 0.0)

        if pending_sells:
            reject("sell_pending_at_end", sum(len(items) for items in pending_sells.values()))

        held = {lot.code for lot in ledger.lots}
        final_asset = ledger.snapshot({c: marks[c] for c in held}).total_asset if held else ledger.cash
        final_asset += sum(amount for _, amount in dividend_receivables)
        closed_pnls = self._closed_trade_pnls(trades, corporate_actions)
        wins = sum(1 for x in closed_pnls if x > 0)
        gross_profit = sum(x for x in closed_pnls if x > 0)
        gross_loss = -sum(x for x in closed_pnls if x < 0)
        pf = gross_profit / gross_loss if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0.0)
        return BacktestReport(
            self.initial_cash, final_asset, final_asset / self.initial_cash - 1,
            len(trades), wins / len(closed_pnls) if closed_pnls else 0.0,
            pf, max_dd, total_fees, total_slippage_cost, rejected, tuple(equity), tuple(trades),
            len(closed_pnls), sum(closed_pnls),
        )

    @staticmethod
    def _closed_trade_pnls(
        trades: list[BacktestTrade],
        corporate_actions: Iterable[BacktestCorporateAction] = (),
    ) -> list[float]:
        # Each lot stores [remaining quantity, unit cost, buy date,
        # net dividend entitlement per share]. Entitlements are economic
        # income earned on ex-date, independent of the later cash payable date.
        lots: dict[str, list[list[float | date]]] = {}
        results: list[float] = []
        actions = sorted(corporate_actions, key=lambda item: (item.effective_date, item.code, item.action_id))
        applied_actions: set[str] = set()
        for t in trades:
            d = t.executed_at.date()
            for action in actions:
                if action.action_id in applied_actions or action.effective_date > d:
                    continue
                book_for_action = lots.get(action.code, [])
                for lot in book_for_action:
                    if lot[2] < action.effective_date:
                        # Award the entitlement to the pre-ex-date shares only.
                        lot[3] = float(lot[3]) + action.cash_dividend_per_share * (1.0 - action.withholding_rate)
                        # A split changes shares per unit but not total accrued
                        # dividend value, so the per-share amount scales inversely.
                        scaled = float(lot[0]) * action.split_numerator / action.split_denominator
                        lot[0] = scaled
                        lot[1] = float(lot[1]) * action.split_denominator / action.split_numerator
                        lot[3] = float(lot[3]) * action.split_denominator / action.split_numerator
                applied_actions.add(action.action_id)
            book = lots.setdefault(t.code, [])
            if t.side == Side.BUY:
                book.append([float(t.quantity), t.price + t.fees / t.quantity, d, 0.0])
                continue
            remaining = float(t.quantity)
            pnl = -t.fees
            for lot in book:
                if remaining <= 0:
                    break
                if lot[2] >= d:
                    continue
                take = min(float(lot[0]), remaining)
                pnl += take * (t.price - float(lot[1]) + float(lot[3]))
                lot[0] = float(lot[0]) - take
                remaining -= take
            # A sell fill is a realized exit tranche even when other shares
            # from the entry lot remain open. The ledger has already guaranteed
            # that the complete sell order was matched to sellable holdings.
            if remaining == 0:
                results.append(pnl)
        return results


def chronological_split(timestamps: Iterable[datetime], train_ratio: float = 0.6,
                        validation_ratio: float = 0.2) -> tuple[tuple[datetime, ...], tuple[datetime, ...], tuple[datetime, ...]]:
    """Deterministic chronological train/validation/test split; no shuffling."""
    if not (0 < train_ratio < 1 and 0 < validation_ratio < 1 and train_ratio + validation_ratio < 1):
        raise ValueError("训练集和验证集比例必须为正，且总和小于1")
    values = sorted(set(timestamps))
    if len(values) < 3:
        raise ValueError("至少需要3个不同时间点进行时间序列切分")
    if any(t.tzinfo is None or t.utcoffset() is None for t in values):
        raise ValueError("切分时间必须带时区")
    a = max(1, min(len(values) - 2, int(len(values) * train_ratio)))
    b = max(a + 1, min(len(values) - 1, int(len(values) * (train_ratio + validation_ratio))))
    return tuple(values[:a]), tuple(values[a:b]), tuple(values[b:])

@dataclass(frozen=True)
class WalkForwardFold:
    train: tuple[datetime, ...]
    validation: tuple[datetime, ...]
    test: tuple[datetime, ...]


def walk_forward_splits(timestamps: Iterable[datetime], train_size: int,
                        validation_size: int, test_size: int,
                        step_size: int | None = None) -> tuple[WalkForwardFold, ...]:
    """Build chronological expanding-train folds; no shuffle or overlap leakage.

    This creates date windows only. The caller must independently fit/tune on
    train, select on validation, and report untouched test performance per fold.
    """
    values = sorted(set(timestamps))
    if any(t.tzinfo is None or t.utcoffset() is None for t in values):
        raise ValueError("切分时间必须带时区")
    if min(train_size, validation_size, test_size) <= 0:
        raise ValueError("训练、验证和测试窗口长度必须为正数")
    step = test_size if step_size is None else step_size
    if step <= 0:
        raise ValueError("步长必须为正数")
    folds: list[WalkForwardFold] = []
    validation_start = train_size
    while validation_start + validation_size + test_size <= len(values):
        train = tuple(values[:validation_start])
        validation = tuple(values[validation_start:validation_start + validation_size])
        test = tuple(values[validation_start + validation_size:
                            validation_start + validation_size + test_size])
        folds.append(WalkForwardFold(train, validation, test))
        validation_start += step
    if not folds:
        raise ValueError("历史时间点不足以构造一个完整walk-forward窗口")
    return tuple(folds)

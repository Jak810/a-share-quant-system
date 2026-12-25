"""Reproducible, bounded SMA parameter experiments over chronological periods.

Each period is run from fresh paper cash. Indicator warm-up bars before the
period are visible to the signal generator, but orders are admitted only when
their signal dates fall inside that period. No broker or production authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import product
from math import isfinite
import hashlib
import json
from typing import Sequence

from .backtest import (
    BacktestCorporateAction, BacktestOrder, EventBacktester,
    FeeSchedule, FeeScheduleBook, HistoricalBar,
)
from .ledger import Side
from .signals import sma_crossover_orders
from .strategy_comparison import _adjusted_signal_bars


def _require_sha256(value: object, name: str) -> str:
    if (not isinstance(value, str) or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)):
        raise ValueError(f"{name}必须为64位小写SHA-256十六进制摘要")
    return value


@dataclass(frozen=True)
class SmaParameters:
    fast_window: int
    slow_window: int


@dataclass(frozen=True)
class PeriodResult:
    start: date
    end: date
    net_return: float
    max_drawdown: float
    trade_count: int
    rejected_orders: tuple[tuple[str, int], ...]
    total_fees: float
    total_slippage_cost: float
    observation_dates: tuple[date, ...] = ()
    daily_returns: tuple[float, ...] = ()
    daily_equity: tuple[float, ...] = ()


@dataclass(frozen=True)
class SmaExperimentResult:
    parameters: SmaParameters
    train: PeriodResult
    validation: PeriodResult
    test: PeriodResult
    validation_rank: int = 0


def _period_result(start: date, end: date, report) -> PeriodResult:
    # The backtester includes pre-period warm-up sessions in its equity curve.
    # Persist only observations inside [start, end), using fresh period cash as
    # the prior-equity baseline for the first included session.
    selected = tuple((day, equity) for day, equity in report.equity_curve
                     if start <= day < end)
    prior_equity = report.initial_cash
    daily_returns = []
    for _, equity in selected:
        daily_returns.append(equity / prior_equity - 1.0)
        prior_equity = equity
    return PeriodResult(
        start, end, report.net_return, report.max_drawdown,
        report.trade_count, tuple(sorted(report.rejected_orders.items())),
        report.total_fees, report.total_slippage_cost,
        tuple(day for day, _ in selected),
        tuple(daily_returns),
        tuple(equity for _, equity in selected),
    )


def _sma_segment_seed_orders(
    bars: Sequence[HistoricalBar], *, fast_window: int, slow_window: int,
    quantity: int, boundary: date,
) -> tuple[BacktestOrder, ...]:
    """Seed a fresh segment when the completed boundary state is already long.

    A walk-forward partition starts with a fresh ledger, but its strategy
    indicators may use all completed history through the boundary. If the
    fast average is above the slow average at that point, create a synthetic
    boundary signal so the segment can enter on its first eligible session.
    """
    grouped: dict[str, list[HistoricalBar]] = {}
    for bar in bars:
        if bar.timestamp.date() <= boundary:
            grouped.setdefault(bar.code, []).append(bar)
    seeds = []
    for code, history in sorted(grouped.items()):
        history.sort(key=lambda item: item.timestamp)
        if len(history) < slow_window:
            continue
        closes = [item.close for item in history]
        fast = sum(closes[-fast_window:]) / fast_window
        slow = sum(closes[-slow_window:]) / slow_window
        if fast > slow:
            last = history[-1]
            seeds.append(BacktestOrder(
                order_id=f"sma-{code}-{boundary.isoformat()}-segment-seed-buy",
                code=code, side=Side.BUY, quantity=quantity,
                signal_at=last.timestamp,
                source="sma-crossover-research-segment-seed",
            ))
    return tuple(seeds)


def run_sma_parameter_grid(
    bars: Sequence[HistoricalBar],
    *,
    fast_windows: Sequence[int],
    slow_windows: Sequence[int],
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule | FeeScheduleBook,
    quantity: int = 100,
    max_combinations: int = 100,
    corporate_actions: Sequence[BacktestCorporateAction] = (),
) -> tuple[SmaExperimentResult, ...]:
    """Run a bounded grid; rank only by validation return, never test return.

    Signal-date windows are [first observed date, train_end),
    (train_end, validation_end), and (validation_end, test_end). Each end
    boundary is excluded so a signal cannot be counted when its next-session
    fill would fall outside the measured window. Indicator warm-up bars remain
    visible before each start. Every period starts with fresh cash and no
    carried positions; this is an isolated signal-quality experiment, not a
    continuous portfolio simulation. The final test is reported but never
    used for ranking.
    """
    if not bars:
        raise ValueError("历史行情不能为空")
    if not all(isinstance(x, date) for x in (train_end, validation_end, test_end)):
        raise ValueError("分段边界必须为date")
    if not train_end < validation_end < test_end:
        raise ValueError("必须满足train_end < validation_end < test_end")
    if isinstance(max_combinations, bool) or not isinstance(max_combinations, int) or max_combinations < 1:
        raise ValueError("max_combinations必须为正整数")
    fasts = tuple(fast_windows)
    slows = tuple(slow_windows)
    if not fasts or not slows:
        raise ValueError("参数网格不能为空")
    if len(fasts) * len(slows) > max_combinations:
        raise ValueError("参数组合超过max_combinations上限")
    if len(set(fasts)) != len(fasts) or len(set(slows)) != len(slows):
        raise ValueError("参数网格不得包含重复窗口")
    combos = tuple(product(fasts, slows))
    for fast, slow in combos:
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (fast, slow)):
            raise ValueError("均线参数必须为整数且不得为布尔值")
        if fast < 1 or slow <= fast:
            raise ValueError("每组参数必须满足1 <= fast_window < slow_window")
    dates = [bar.timestamp.date() for bar in bars]
    if dates != sorted(dates):
        raise ValueError("输入K线必须按交易日期排序")
    if len(set(dates)) < 3 or max(dates) < test_end or min(dates) > train_end:
        raise ValueError("行情必须覆盖训练、验证和测试区间")
    if len({(bar.code, bar.timestamp) for bar in bars}) != len(bars):
        raise ValueError("行情包含重复证券时间戳")
    if not isinstance(fees, (FeeSchedule, FeeScheduleBook)):
        raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")
    if (not isinstance(corporate_actions, Sequence)
            or isinstance(corporate_actions, (str, bytes))
            or any(not isinstance(item, BacktestCorporateAction) for item in corporate_actions)):
        raise TypeError("corporate_actions必须为BacktestCorporateAction序列")

    signal_bars = _adjusted_signal_bars(bars, corporate_actions)
    first_date = min(dates)
    periods = ((first_date, train_end), (train_end, validation_end),
               (validation_end, test_end))
    output = []
    for fast, slow in combos:
        all_orders = sma_crossover_orders(
            signal_bars, fast_window=fast, slow_window=slow, quantity=quantity)
        period_results = []
        for index, (start, end) in enumerate(periods):
            # Keep pre-period bars for indicator warm-up, but only admit
            # signals from the active period. The end-date signal is excluded
            # because its next-session fill lies outside the measured period.
            eligible = [o for o in all_orders
                        if (o.signal_at.date() >= start if index == 0 else o.signal_at.date() > start)
                        and o.signal_at.date() < end]
            if index > 0:
                # Each validation/test segment has a fresh ledger. Rebuild
                # the indicator state at its left boundary and seed a buy
                # when the strategy is already long, rather than waiting for
                # a new crossover that may never occur inside the segment.
                eligible.extend(_sma_segment_seed_orders(
                    signal_bars, fast_window=fast, slow_window=slow,
                    quantity=quantity, boundary=start,
                ))
            visible_bars = [bar for bar in bars if bar.timestamp.date() < end]
            if not visible_bars:
                raise ValueError("区间内没有可用行情")
            period_actions = tuple(
                action for action in corporate_actions
                if start <= action.effective_date < end
            )
            report = EventBacktester(initial_cash, fees).run(
                visible_bars, eligible, period_actions
            )
            period_results.append(_period_result(start, end, report))
        output.append(SmaExperimentResult(SmaParameters(fast, slow), *period_results))

    # Validation-only ranking. Test metrics are deliberately not consulted.
    ranked = sorted(output, key=lambda r: (-r.validation.net_return,
                                            r.validation.max_drawdown,
                                            r.parameters.fast_window,
                                            r.parameters.slow_window))
    ranks = {(r.parameters.fast_window, r.parameters.slow_window): i + 1
             for i, r in enumerate(ranked)}
    return tuple(SmaExperimentResult(r.parameters, r.train, r.validation, r.test,
                                     ranks[(r.parameters.fast_window, r.parameters.slow_window)])
                 for r in ranked)



def run_sma_parameter_grid_from_store(
    store,
    codes: Sequence[str],
    start_date: date,
    end_date: date,
    *,
    source: str,
    adjustment_basis: str,
    fast_windows: Sequence[int],
    slow_windows: Sequence[int],
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule | FeeScheduleBook,
    quantity: int = 100,
    max_combinations: int = 100,
    quality_evidence=None,
    corporate_actions: Sequence[BacktestCorporateAction] = (),
) -> tuple[SmaExperimentResult, ...]:
    """Load one explicitly selected market-data series and run the SMA grid.

    This convenience bridge does not certify calendar completeness, vendor
    truth, point-in-time corporate actions, or survivorship-free universe data.
    Quality evidence is mandatory and must bind the exact canonical snapshot.
    Its attestations still require independent source verification; this method
    cannot prove vendor truth, calendar completeness, or survivorship freedom.
    """
    from .market_store import SQLiteMarketStore

    if not isinstance(store, SQLiteMarketStore):
        raise TypeError("store必须为SQLiteMarketStore")
    if (not isinstance(codes, Sequence) or isinstance(codes, (str, bytes))
            or not codes or any(not isinstance(code, str) or not code or code != code.strip()
                                for code in codes)):
        raise ValueError("codes必须为规范的非空证券代码序列")
    if len(set(codes)) != len(codes):
        raise ValueError("codes不得包含重复证券")
    if type(start_date) is not date or type(end_date) is not date or end_date < start_date:
        raise ValueError("行情读取起止日期无效")
    if not isinstance(source, str) or not source or source != source.strip():
        raise ValueError("必须明确指定单一数据来源")
    if adjustment_basis not in {"raw", "forward", "backward"}:
        raise ValueError("必须明确指定复权口径")
    stored = store.load_bars(tuple(codes), start_date, end_date,
                             source=source, adjustment_basis=adjustment_basis)
    observed_codes = {bar.code for bar in stored}
    missing = sorted(set(codes) - observed_codes)
    if missing:
        raise ValueError("行情库未覆盖请求证券: " + ",".join(missing))
    if quality_evidence is None:
        raise ValueError("必须提供与本次行情快照绑定的数据质量证据")
    from .data_quality import DatasetQualityEvidence
    if not isinstance(quality_evidence, DatasetQualityEvidence):
        raise TypeError("quality_evidence必须为DatasetQualityEvidence")
    canonical_rows = [{
        "code": bar.code, "timestamp": bar.timestamp.isoformat(),
        "open": float(bar.open), "high": float(bar.high), "low": float(bar.low),
        "close": float(bar.close), "volume": float(bar.volume), "amount": float(bar.amount),
        "source": bar.source, "adjustment_basis": bar.adjustment_basis,
        "suspended": bar.suspended, "limit_up": bar.limit_up,
        "limit_down": bar.limit_down,
    } for bar in stored]
    snapshot_payload = json.dumps(canonical_rows, sort_keys=True, separators=(",", ":"),
                                  ensure_ascii=False, allow_nan=False).encode("utf-8")
    snapshot_sha256 = hashlib.sha256(snapshot_payload).hexdigest()
    if quality_evidence.dataset_sha256 != snapshot_sha256:
        raise ValueError("数据质量证据摘要与实际行情快照不匹配")
    if not quality_evidence.eligible:
        raise ValueError("数据质量门禁未通过: " + ",".join(quality_evidence.blockers))
    if quality_evidence.observation_count != len(stored):
        raise ValueError("数据质量证据观测数与实际行情快照不匹配")
    bars = tuple(HistoricalBar(
        code=bar.code, timestamp=bar.timestamp, open=bar.open, close=bar.close,
        source=bar.source, suspended=bar.suspended,
        limit_up=bar.limit_up, limit_down=bar.limit_down,
    ) for bar in stored)
    return run_sma_parameter_grid(
        bars, fast_windows=fast_windows, slow_windows=slow_windows,
        train_end=train_end, validation_end=validation_end, test_end=test_end,
        initial_cash=initial_cash, fees=fees, quantity=quantity,
        max_combinations=max_combinations,
        corporate_actions=corporate_actions,
    )


def _fee_config(fees: FeeSchedule | FeeScheduleBook) -> dict:
    if isinstance(fees, FeeSchedule):
        return {
            "kind": "static",
            "commission_rate": fees.commission_rate,
            "minimum_commission": fees.minimum_commission,
            "sell_tax_rate": fees.sell_tax_rate,
            "transfer_rate": fees.transfer_rate,
            "slippage_bps": fees.slippage_bps,
        }
    if isinstance(fees, FeeScheduleBook):
        return {
            "kind": "effective_dated",
            "schedules": [
                {
                    "effective_from": item.effective_from.isoformat(),
                    "effective_to": item.effective_to.isoformat() if item.effective_to else None,
                    "commission_rate": item.fees.commission_rate,
                    "minimum_commission": item.fees.minimum_commission,
                    "sell_tax_rate": item.fees.sell_tax_rate,
                    "transfer_rate": item.fees.transfer_rate,
                    "slippage_bps": item.fees.slippage_bps,
                }
                for item in fees.schedules
            ],
        }
    raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")


def run_registered_sma_parameter_grid(
    bars: Sequence[HistoricalBar],
    *,
    fast_windows: Sequence[int],
    slow_windows: Sequence[int],
    train_end: date,
    validation_end: date,
    test_end: date,
    initial_cash: float,
    fees: FeeSchedule | FeeScheduleBook,
    recorder,
    candidate_id: str,
    family_id: str,
    run_id: str,
    dataset_sha256: str,
    dataset_cutoff,
    artifact_sha256: str,
    created_by: str,
    quantity: int = 100,
    max_combinations: int = 100,
    clock=None,
    corporate_actions: Sequence[BacktestCorporateAction] = (),
) -> tuple[SmaExperimentResult, ...]:
    """Execute each SMA trial under the durable research-family recorder.

    The recorder writes a STARTED event before each parameter combination runs,
    then stores the exact parameters, chronological boundaries and bounded
    train/validation/test metrics. Every attempted combination is recorded,
    including failed/abandoned attempts handled by the recorder. This function
    does not manufacture statistical p-values or claim family completeness:
    upstream callers must submit every attempted variant to the same family.
    """
    from datetime import datetime, timezone
    import hashlib
    import json

    if not callable(getattr(recorder, "run_experiment", None)):
        raise TypeError("recorder必须提供run_experiment")
    if not isinstance(fees, (FeeSchedule, FeeScheduleBook)):
        raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")
    for name, value in (("candidate_id", candidate_id), ("family_id", family_id),
                        ("run_id", run_id), ("created_by", created_by)):
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError(name + "必须为规范非空字符串")
    dataset_sha256 = _require_sha256(dataset_sha256, "dataset_sha256")
    artifact_sha256 = _require_sha256(artifact_sha256, "artifact_sha256")
    if clock is None:
        clock = lambda: datetime.now(timezone.utc)
    if not callable(clock):
        raise TypeError("clock必须可调用")
    from datetime import datetime
    if (not isinstance(dataset_cutoff, datetime) or dataset_cutoff.tzinfo is None
            or dataset_cutoff.utcoffset() is None):
        raise ValueError("dataset_cutoff必须为带时区datetime")
    if type(train_end) is not date or type(validation_end) is not date or type(test_end) is not date:
        raise ValueError("训练、验证和测试边界必须为date")
    if not train_end < validation_end < test_end:
        raise ValueError("训练、验证和测试边界必须严格递增")
    if not bars or any(bar.timestamp > dataset_cutoff for bar in bars):
        raise ValueError("行情时间晚于数据可用截止时间，拒绝潜在前视数据")
    if (not isinstance(corporate_actions, Sequence)
            or isinstance(corporate_actions, (str, bytes))
            or any(not isinstance(item, BacktestCorporateAction) for item in corporate_actions)):
        raise TypeError("corporate_actions必须为BacktestCorporateAction序列")
    if not isinstance(fees, (FeeSchedule, FeeScheduleBook)):
        raise TypeError("fees必须为FeeSchedule或FeeScheduleBook")
    fasts, slows = tuple(fast_windows), tuple(slow_windows)
    if not fasts or not slows or len(fasts) * len(slows) > max_combinations:
        raise ValueError("参数网格为空或超过max_combinations上限")
    if len(set(fasts)) != len(fasts) or len(set(slows)) != len(slows):
        raise ValueError("参数网格不得包含重复窗口")

    recorded_results = []
    for fast in fasts:
        for slow in slows:
            if (isinstance(fast, bool) or not isinstance(fast, int)
                    or isinstance(slow, bool) or not isinstance(slow, int)
                    or fast < 1 or slow <= fast):
                raise ValueError("每组参数必须满足1 <= fast_window < slow_window")
            config = {
                "strategy": "sma_crossover",
                "fast_window": fast, "slow_window": slow,
                "train_end": train_end.isoformat(),
                "validation_end": validation_end.isoformat(),
                "test_end": test_end.isoformat(),
                "initial_cash": float(initial_cash), "quantity": quantity,
                "fees": _fee_config(fees),
                "corporate_actions": [
                    {
                        "action_id": item.action_id, "code": item.code,
                        "effective_date": item.effective_date.isoformat(),
                        "split_numerator": item.split_numerator,
                        "split_denominator": item.split_denominator,
                        "cash_dividend_per_share": item.cash_dividend_per_share,
                        "withholding_rate": item.withholding_rate,
                        "payable_date": item.payable_date.isoformat(),
                        "source": item.source,
                    }
                    for item in corporate_actions
                ],
            }
            config_bytes = json.dumps(
                config, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            ).encode("utf-8")
            config_sha256 = hashlib.sha256(config_bytes).hexdigest()
            experiment_id = f"{run_id}:sma:{fast}:{slow}"
            executed_result = []
            def execute(fast=fast, slow=slow):
                result = run_sma_parameter_grid(
                    bars, fast_windows=(fast,), slow_windows=(slow,),
                    train_end=train_end, validation_end=validation_end,
                    test_end=test_end, initial_cash=initial_cash, fees=fees,
                    quantity=quantity, max_combinations=1,
                    corporate_actions=corporate_actions,
                )[0]
                def period(value):
                    return {
                        "start": value.start.isoformat(),
                        "end": value.end.isoformat(),
                        "net_return": value.net_return,
                        "max_drawdown": value.max_drawdown,
                        "trade_count": value.trade_count,
                        "rejected_orders": dict(value.rejected_orders),
                        "total_fees": value.total_fees,
                        "total_slippage_cost": value.total_slippage_cost,
                        "observation_dates": [day.isoformat() for day in value.observation_dates],
                        "daily_returns": list(value.daily_returns),
                        "daily_equity": list(value.daily_equity),
                    }
                executed_result.append(result)
                return {
                    "strategy": "sma_crossover",
                    "parameters": {"fast_window": fast, "slow_window": slow},
                    "train": period(result.train),
                    "validation": period(result.validation),
                    "test": period(result.test),
                    "validation_rank": result.validation_rank,
                }
            recorder.run_experiment(
                candidate_id, execute=execute, clock=clock,
                family_id=family_id, experiment_id=experiment_id,
                dataset_sha256=dataset_sha256, dataset_cutoff=dataset_cutoff,
                config_sha256=config_sha256, artifact_sha256=artifact_sha256,
                created_by=created_by,
            )
            if len(executed_result) != 1:
                raise RuntimeError("实验记录成功但缺少对应的内存回测结果")
            recorded_results.append(executed_result[0])

    ranked = sorted(recorded_results, key=lambda r: (
        -r.validation.net_return, r.validation.max_drawdown,
        r.parameters.fast_window, r.parameters.slow_window,
    ))
    return tuple(
        SmaExperimentResult(r.parameters, r.train, r.validation, r.test, index + 1)
        for index, r in enumerate(ranked)
    )

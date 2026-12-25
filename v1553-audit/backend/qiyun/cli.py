"""Command-line entry points for safe local research workflows.

Commands never connect to a broker. Historical exchange flags must be supplied
explicitly; the CLI does not infer them from ticker prefixes or current rules.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Sequence

from .akshare_provider import AkShareDailyProvider
from .backtest import FeeSchedule
from .data_ingest import load_ohlcv_csv
from .historical_flags import HistoricalFlagsCsvResolver
from .market_store import BarRequest, SQLiteMarketStore, sync_provider
from .fees import FeeScheduleBook
from .plan_backtest import PlanBar, PlanCorporateAction, run_plan_walk_forward
from .strategy import build_plan


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("日期必须使用YYYY-MM-DD") from exc


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    raise TypeError(f"不能序列化类型: {type(value).__name__}")


def _emit(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, default=_json_default,
                     sort_keys=True, allow_nan=False))


def _add_store_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--store", required=True, help="SQLite行情库文件路径")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qiyun",
        description="启运量化研究CLI（仅研究/回测，不连接券商）",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    update = commands.add_parser("update", help="导入CSV行情或使用AkShare同步")
    _add_store_argument(update)
    update_source = update.add_mutually_exclusive_group(required=True)
    update_source.add_argument("--csv", help="含完整OHLCV及历史交易标记的标准CSV")
    update_source.add_argument("--akshare", action="store_true", help="使用AkShare日线适配器")
    update.add_argument("--source", help="CSV声明的数据来源标识")
    update.add_argument("--flags-csv", help="AkShare所需的权威历史交易标记CSV")
    update.add_argument("--codes", nargs="+", help="AkShare证券代码列表")
    update.add_argument("--start", type=_date, help="AkShare起始日期")
    update.add_argument("--end", type=_date, help="AkShare结束日期")
    update.add_argument("--adjustment", choices=("raw", "forward", "backward"), default="raw")

    backtest = commands.add_parser("backtest", help="运行StrategyPlan的训练/验证/测试回测")
    _add_store_argument(backtest)
    backtest.add_argument("--code", required=True)
    backtest.add_argument("--source", required=True)
    backtest.add_argument("--start", type=_date, required=True)
    backtest.add_argument("--end", type=_date, required=True)
    backtest.add_argument("--train-end", type=_date, required=True)
    backtest.add_argument("--validation-end", type=_date, required=True)
    backtest.add_argument("--test-end", type=_date, required=True)
    backtest.add_argument("--initial-cash", type=float, required=True)
    backtest.add_argument("--fees-json", help="按生效日期配置的费用JSON")
    backtest.add_argument("--commission-rate", type=float)
    backtest.add_argument("--minimum-commission", type=float)
    backtest.add_argument("--sell-tax-rate", type=float)
    backtest.add_argument("--transfer-rate", type=float)
    backtest.add_argument("--slippage-bps", type=float)
    backtest.add_argument("--corporate-actions-json", help="已核验公司行为JSON")
    backtest.add_argument("--max-stop-pct", type=float, default=0.10)

    signal = commands.add_parser("signal", help="基于历史OHLC生成结构策略计划")
    _add_store_argument(signal)
    signal.add_argument("--code", required=True)
    signal.add_argument("--source", required=True)
    signal.add_argument("--start", type=_date, required=True)
    signal.add_argument("--end", type=_date, required=True)
    signal.add_argument("--adjustment", choices=("raw", "forward", "backward"), default="raw")
    signal.add_argument("--max-stop-pct", type=float, default=0.10)

    return parser


def _update(args: argparse.Namespace) -> int:
    store = SQLiteMarketStore(args.store)
    if args.csv:
        if not args.source:
            raise ValueError("CSV导入必须显式提供--source")
        batch = load_ohlcv_csv(args.csv, expected_source=args.source)
        inserted, unchanged = store.write_batch(batch)
        _emit({
            "status": "success",
            "provider": batch.source,
            "batch_sha256": batch.sha256,
            "received_bars": batch.row_count,
            "inserted_bars": inserted,
            "unchanged_bars": unchanged,
            "adjustment_basis": batch.adjustment_basis,
        })
        return 0

    if not args.flags_csv or not args.codes or args.start is None or args.end is None:
        raise ValueError("AkShare更新必须提供--flags-csv、--codes、--start和--end")
    request = BarRequest(tuple(args.codes), args.start, args.end, args.adjustment)
    resolver = HistoricalFlagsCsvResolver.from_csv(args.flags_csv)
    provider = AkShareDailyProvider(flags_resolver=resolver)
    report = sync_provider(provider, request, store)
    _emit(asdict(report))
    return 0


def _backtest(args: argparse.Namespace) -> int:
    if args.end < args.start:
        raise ValueError("--end不能早于--start")
    store = SQLiteMarketStore(args.store)
    bars = store.load_bars(
        (args.code,), args.start, args.end,
        source=args.source, adjustment_basis="raw",
    )
    if len(bars) < 61:
        raise ValueError("计划回测至少需要61根完整OHLC日K")
    plan_bars = tuple(
        PlanBar(
            bar.code, bar.timestamp, bar.open, bar.high, bar.low, bar.close,
            bar.source, bar.suspended, bar.limit_up, bar.limit_down,
        )
        for bar in bars
    )
    static_fee_values = (
        args.commission_rate, args.minimum_commission, args.sell_tax_rate,
        args.transfer_rate, args.slippage_bps,
    )
    if args.fees_json:
        if any(value is not None for value in static_fee_values):
            raise ValueError("--fees-json不得与单组静态费率参数同时使用")
        fees = FeeScheduleBook.from_json(args.fees_json)
    else:
        if any(value is None for value in static_fee_values):
            raise ValueError("必须提供--fees-json，或完整提供五项静态费率参数")
        fees = FeeSchedule(
            args.commission_rate, args.minimum_commission, args.sell_tax_rate,
            args.transfer_rate, args.slippage_bps,
        )

    corporate_actions = ()
    if args.corporate_actions_json:
        try:
            action_payload = json.loads(
                Path(args.corporate_actions_json).read_text(encoding="utf-8")
            )
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("公司行为JSON无法读取或格式无效") from exc
        if not isinstance(action_payload, list):
            raise ValueError("公司行为JSON顶层必须为数组")
        expected = {
            "action_id", "code", "effective_date", "split_numerator",
            "split_denominator", "cash_dividend_per_share", "withholding_rate",
            "payable_date", "source",
        }
        parsed_actions = []
        for index, item in enumerate(action_payload):
            if not isinstance(item, dict) or set(item) != expected:
                raise ValueError(f"公司行为第{index + 1}项字段必须恰好为{sorted(expected)}")
            if (isinstance(item["split_numerator"], bool)
                    or not isinstance(item["split_numerator"], int)
                    or isinstance(item["split_denominator"], bool)
                    or not isinstance(item["split_denominator"], int)
                    or isinstance(item["cash_dividend_per_share"], bool)
                    or not isinstance(item["cash_dividend_per_share"], (int, float))
                    or isinstance(item["withholding_rate"], bool)
                    or not isinstance(item["withholding_rate"], (int, float))):
                raise ValueError(f"公司行为第{index + 1}项数值类型无效")
            try:
                parsed_actions.append(PlanCorporateAction(
                    item["action_id"], item["code"],
                    date.fromisoformat(item["effective_date"]),
                    item["split_numerator"], item["split_denominator"],
                    item["cash_dividend_per_share"], item["withholding_rate"],
                    date.fromisoformat(item["payable_date"]), item["source"],
                ))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"公司行为第{index + 1}项无效: {exc}") from exc
        corporate_actions = tuple(parsed_actions)

    result = run_plan_walk_forward(
        plan_bars,
        train_end=args.train_end,
        validation_end=args.validation_end,
        test_end=args.test_end,
        initial_cash=args.initial_cash,
        fees=fees,
        max_stop_pct=args.max_stop_pct,
        corporate_actions=corporate_actions,
    )
    _emit({
        "status": "research_only",
        "code": args.code,
        "source": args.source,
        "adjustment_basis": "raw",
        "train": asdict(result.train),
        "validation": asdict(result.validation),
        "test": asdict(result.test),
        "corporate_actions_supplied": bool(corporate_actions),
        "fee_schedule_mode": "effective_dated" if isinstance(fees, FeeScheduleBook) else "static",
        "warning": (
            "仅当提供完整、权威且点时有效的公司行为事件时，系统才会校正送转、分红和计划价位；"
            "未提供时不得将包含公司行为的样本用于策略准入。交易日历仍需外部核验。"
        ),
    })
    return 0


def _signal(args: argparse.Namespace) -> int:
    if args.end < args.start:
        raise ValueError("--end不能早于--start")
    # AkShare qfq/hfq series may be adjusted using corporate actions that
    # occurred after a historical requested end date. Such a series leaks
    # future information into a historical signal. Only raw prices are safe
    # for historical as-of requests until an as-of adjustment snapshot exists.
    shanghai_today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    if args.adjustment != "raw" and args.end < shanghai_today:
        raise ValueError(
            "历史日期信号禁止使用前复权/后复权行情；当前数据源无法提供截至--end的点时复权快照"
        )
    store = SQLiteMarketStore(args.store)
    bars = store.load_bars(
        (args.code,), args.start, args.end,
        source=args.source, adjustment_basis=args.adjustment,
    )
    if len(bars) < 61:
        raise ValueError("结构计划至少需要61根完整OHLC日K")
    if any(bar.suspended for bar in bars[-61:]):
        raise ValueError("最近61根K线包含停牌日，拒绝生成结构计划")
    history = [
        {"open": bar.open, "high": bar.high, "low": bar.low,
         "close": bar.close, "volume": bar.volume}
        for bar in bars[-61:]
    ]
    plan = build_plan(args.code, history, bars[-1].close, args.max_stop_pct)
    _emit({
        "status": "research_only",
        "code": args.code,
        "as_of": bars[-1].timestamp.isoformat(),
        "source": args.source,
        "adjustment_basis": args.adjustment,
        "plan": asdict(plan),
        "warning": "仅为研究计划，不构成交易指令或自动委托。",
    })
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "update":
            return _update(args)
        if args.command == "backtest":
            return _backtest(args)
        if args.command == "signal":
            return _signal(args)
        parser.error("未知命令")
    except Exception as exc:
        print(f"qiyun: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Exploratory real-data SMA smoke test; not candidate-grade evidence.

Downloads raw daily OHLC from AkShare and runs a small long-only SMA crossover
through the research-only daily-bar backtester. Historical suspension/limit
flags and corporate actions are not independently verified here, so this
smoke test is deliberately not suitable for strategy admission or profitability
claims. The fee schedule is illustrative, not the user's broker contract.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import akshare as ak

from qiyun.backtest import EventBacktester, FeeSchedule, HistoricalBar
from qiyun.signals import sma_crossover_orders

START = "20250101"
END = "20261224"
CODES = ("600000", "000001")
SHANGHAI = ZoneInfo("Asia/Shanghai")


def main() -> None:
    bars: list[HistoricalBar] = []
    for code in CODES:
        frame = ak.stock_zh_a_hist_em(
            symbol=code, period="daily", start_date=START,
            end_date=END, adjust="",
        )
        if frame is None or frame.empty:
            raise RuntimeError(f"AkShare returned no daily bars for {code}")
        for _, row in frame.iterrows():
            day = date.fromisoformat(str(row["日期"])[:10])
            open_price = float(row["开盘"])
            close_price = float(row["收盘"])
            bars.append(HistoricalBar(
                code=code,
                timestamp=datetime.combine(day, time(15, 0), SHANGHAI),
                open=open_price,
                close=close_price,
                source="akshare_stock_zh_a_hist_em_raw",
                # Explicit exploratory limitation: authoritative historical
                # suspension and limit-state data are not part of this pull.
                suspended=False,
                limit_up=False,
                limit_down=False,
            ))

    bars.sort(key=lambda item: (item.timestamp, item.code))
    if len(bars) < 100:
        raise RuntimeError(f"Insufficient real observations: {len(bars)}")
    if len({(item.code, item.timestamp) for item in bars}) != len(bars):
        raise RuntimeError("Duplicate code/session rows in provider response")

    orders = sma_crossover_orders(
        bars, fast_window=5, slow_window=20, quantity=100,
        source="real-data-sma-5-20-smoke",
    )
    fees = FeeSchedule(
        commission_rate=0.0003,
        minimum_commission=5.0,
        sell_tax_rate=0.0005,
        transfer_rate=0.00001,
        slippage_bps=5.0,
    )
    report = EventBacktester(initial_cash=200000.0, fees=fees).run(bars, orders)

    normalized = "\n".join(
        f"{item.code},{item.timestamp.isoformat()},{item.open:.6f},{item.close:.6f}"
        for item in bars
    ).encode("utf-8")
    result = {
        "status": "completed",
        "source": "AkShare stock_zh_a_hist_em",
        "adjustment_basis": "raw",
        "requested_start": START,
        "requested_end": END,
        "actual_start": min(item.timestamp.date() for item in bars).isoformat(),
        "actual_end": max(item.timestamp.date() for item in bars).isoformat(),
        "codes": list(CODES),
        "bar_count": len(bars),
        "orders_generated": len(orders),
        "fills": report.trade_count,
        "initial_cash_cny": report.initial_cash,
        "final_asset_cny": report.final_asset,
        "net_return": report.net_return,
        "max_drawdown": report.max_drawdown,
        "fees_cny": report.total_fees,
        "slippage_cost_cny": report.total_slippage_cost,
        "rejected_orders": report.rejected_orders,
        "raw_ohlc_sha256": hashlib.sha256(normalized).hexdigest(),
        "strategy": "long-only SMA(5)/SMA(20), 100 shares per order",
        "execution_model": "next-session daily open; not auction-accurate",
        "limitations": [
            "Historical suspension and limit-up/limit-down flags were not independently verified; false flags were used only for this exploratory smoke test.",
            "Corporate actions were not independently imported; raw price series may contain ex-date discontinuities.",
            "Fee assumptions are illustrative and are not the user's broker contract.",
            "This result is not candidate-grade evidence, not a profitability claim, and grants no trading permission.",
        ],
    }
    out = Path("artifacts")
    out.mkdir(exist_ok=True)
    (out / "real_data_sma_smoke.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

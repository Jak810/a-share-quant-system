"""China-node PAPER pipeline.

Runs without US services, broker packages, or a phone. Quotes come from
injected fixtures. Orders and fills are labelled SIMULATED/PAPER.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .market_rules import classify_ashare_session, is_exchange_open
from .notification_outbox import NotificationOutbox
from .paper_account_store import SQLitePaperAccount
from .public_quotes import PublicQuoteAdapter, detect_quote_defects, failover_quote
from .signed_strategy_package import ChinaNodePackageStore
from .ledger import Fill, Side


@dataclass(frozen=True)
class ChinaNodeDayResult:
    session_date: date
    phases: tuple[str, ...]
    quote_source: str
    defects: dict
    cash: float
    positions: dict
    package_id: str
    label: str = "SIMULATED/PAPER"
    live_permission: bool = False


def run_china_node_day(
    *,
    root: Path,
    session_date: date,
    adapters: list[PublicQuoteAdapter],
    packages: ChinaNodePackageStore,
    code: str,
    now: datetime,
) -> ChinaNodeDayResult:
    if not is_exchange_open(session_date):
        raise ValueError("休市日不得运行中国节点交易日")
    package = packages.active_while_disconnected()
    phases = tuple(
        classify_ashare_session(hour, minute, exchange="SSE", as_of=session_date)
        for hour, minute in ((9, 20), (10, 0), (14, 58), (15, 10))
    )
    tick = failover_quote(adapters, code, now)
    defects = detect_quote_defects(
        [tick], now=now, stale_after=timedelta(minutes=5), expected_codes=(code,),
    )
    account_path = root / "paper.sqlite"
    store = SQLitePaperAccount(account_path)
    try:
        store.create_account("china-paper", 100000.0)
    except Exception:
        pass
    fill = Fill(
        f"sim-{session_date.isoformat()}", code, Side.BUY, 100, tick.price, 5.0,
        datetime(session_date.year, session_date.month, session_date.day, 10, 0, tzinfo=now.tzinfo),
        "SIMULATED/PAPER",
    )
    result = store.apply_session(
        "china-paper", session_date, (fill,), {code: tick.price},
        data_source=tick.source, data_sha256="d" * 64,
        calendar_source="phase1-calendar", calendar_sha256="e" * 64,
    )
    outbox = NotificationOutbox(root / "outbox.sqlite")
    notice_id = f"sig-{session_date.isoformat()}"
    if not any(item["notification_id"] == notice_id for item in outbox.after_seq(0)):
        outbox.append(
            notice_id, now, "signal",
            f"SIMULATED/PAPER {package.package_id} {code}",
        )
    return ChinaNodeDayResult(
        session_date, phases, tick.source, defects,
        result.snapshot.cash, dict(result.snapshot.positions), package.package_id,
    )

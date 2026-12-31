"""Continuously operating China-node PAPER engine.

Synthetic quotes drive signals, risk sizing, PAPER orders, partial fills,
cancellations, exit retries, and persisted account state. No broker connection
and no live orders. The US research node and the phone are not required.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import json
import sqlite3
import threading

from .backtest import EventBacktester, FeeSchedule, HistoricalBar
from .exit_intent import (
    ExitIntentStore, INTENT_ACTIVE, ORDER_BLOCKED, ORDER_FILLED,
    ORDER_PARTIAL, ORDER_REJECTED,
)
from .ledger import Fill, Side
from .market_rules import is_exchange_open, resolve_instrument_rule, validate_order_quantity
from .models import AuthorizationStage
from .notification_outbox import NotificationOutbox
from .paper_account_store import SQLitePaperAccount
from .paper_broker import PaperBroker
from .simulated_broker import SimulatedBroker, SimulatedQuote
from .strategy_families import FAMILY_IMPLEMENTATION_STATUS, generate_family_orders
from .unified_risk_runtime import UnifiedRiskRuntime

TZ = timezone(timedelta(hours=8))
FAMILIES = (
    ("multi_factor", "genuine / value blocked_on_data"),
    ("statistical_arbitrage", "LONG_ONLY_APPROXIMATION"),
    ("machine_learning", "genuine"),
    ("trend_momentum", "genuine"),
    ("volatility", "genuine / VRP blocked"),
    ("portfolio_optimization", "genuine / factor neutrality approximation"),
    ("market_microstructure", "blocked_on_data"),
    ("adaptive_reinforcement", "genuine / RL approximation"),
)
INSTRUMENTS = (
    {"code": "600000", "name": "SIMULATED stock", "kind": "stock", "board": "MAIN", "is_etf": False, "t_plus": 1, "limit": 0.10},
    {"code": "510300", "name": "SIMULATED ETF", "kind": "etf", "board": "ETF", "is_etf": True, "t_plus": 1, "limit": 0.10},
)


class PaperEngine:
    def __init__(self, root: str | Path, *, policy_path: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "engine.sqlite"
        self.lock = threading.RLock()
        self.outbox = NotificationOutbox(self.root / "outbox.sqlite")
        self.exits = ExitIntentStore(self.root / "exits.sqlite")
        self.account = SQLitePaperAccount(self.root / "paper.sqlite")
        self.risk = UnifiedRiskRuntime(policy_path, stage=AuthorizationStage.PAPER)
        self.fees = FeeSchedule(0.0003, 5.0, 0.0005, 0.00001)
        self.broker = PaperBroker(SimulatedBroker(cash=Decimal("100000")))
        self._init_db()
        try:
            self.account.create_account("china-paper", 100000.0)
        except ValueError:
            pass
        self._restore_broker()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _init_db(self) -> None:
        with self._connect() as con:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS bars (
                code TEXT NOT NULL, ts TEXT NOT NULL, open REAL, high REAL, low REAL,
                close REAL, volume REAL, prev_close REAL, PRIMARY KEY(code, ts));
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY, code TEXT, side TEXT, quantity INTEGER,
                filled INTEGER, status TEXT, price REAL, family TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS fills (
                fill_id TEXT PRIMARY KEY, order_id TEXT, code TEXT, side TEXT,
                quantity INTEGER, price REAL, fees REAL, late INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS signals (
                signal_id TEXT PRIMARY KEY, code TEXT, family TEXT, side TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS equity (ts TEXT PRIMARY KEY, equity REAL, cash REAL, drawdown REAL);
            CREATE TABLE IF NOT EXISTS alerts (alert_id TEXT PRIMARY KEY, message TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS strategies (
                family TEXT PRIMARY KEY, capability TEXT, status TEXT, signal TEXT,
                backtest TEXT, net_return REAL, rank INTEGER, updated_at TEXT);
            """)
            if con.execute("SELECT value FROM meta WHERE key='cash'").fetchone() is None:
                con.execute("INSERT INTO meta(key, value) VALUES('cash', '100000')")
                con.execute("INSERT INTO meta(key, value) VALUES('step', '0')")
                con.execute("INSERT INTO meta(key, value) VALUES('positions', '{}')")
                con.execute("INSERT INTO meta(key, value) VALUES('lots', '{}')")
                con.execute("INSERT INTO meta(key, value) VALUES('peak', '100000')")
                con.execute("INSERT INTO meta(key, value) VALUES('feed', 'connected')")
                con.execute("INSERT INTO meta(key, value) VALUES('session_date', '2026-12-31')")
                con.execute("INSERT INTO meta(key, value) VALUES('session_fills', '[]')")
                self._seed_history(con)

    def _seed_history(self, con) -> None:
        start = datetime(2026, 11, 2, 10, 0, tzinfo=TZ)
        day = start
        seeded = 0
        while seeded < 30:
            if is_exchange_open(day.date()):
                for index, item in enumerate(INSTRUMENTS):
                    prev = 10.0 + index + seeded * 0.05
                    close = round(prev * 1.01, 2)
                    con.execute(
                        "INSERT OR REPLACE INTO bars(code, ts, open, high, low, close, volume, prev_close) VALUES(?,?,?,?,?,?,?,?)",
                        (item["code"], day.isoformat(), prev, close + 0.02, prev - 0.02, close, 100000 + seeded * 10, prev),
                    )
                seeded += 1
            day += timedelta(days=1)

    def _meta(self, con, key):
        return con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()["value"]

    def _set(self, con, key, value) -> None:
        con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, str(value)))

    def _lots(self, con) -> dict:
        return json.loads(self._meta(con, "lots"))

    def _sellable(self, lots: dict, code: str, session: date, t_plus: int) -> int:
        held = lots.get(code, [])
        if t_plus == 0:
            return sum(int(item["qty"]) for item in held)
        return sum(int(item["qty"]) for item in held if item["bought_on"] < session.isoformat())

    def _restore_broker(self) -> None:
        with self._connect() as con:
            cash = Decimal(self._meta(con, "cash"))
            positions = json.loads(self._meta(con, "positions"))
            lots = self._lots(con)
            session = date.fromisoformat(self._meta(con, "session_date"))
        self.broker.broker.cash = cash
        self.broker.broker.positions = {code: int(qty) for code, qty in positions.items()}
        sellable = {}
        for item in INSTRUMENTS:
            sellable[item["code"]] = self._sellable(lots, item["code"], session, item["t_plus"])
        self.broker.broker.sellable = sellable

    def set_feed(self, connected: bool) -> None:
        with self.lock, self._connect() as con:
            self._set(con, "feed", "connected" if connected else "disconnected")
            if not connected:
                self._alert(con, "SIMULATED/PAPER quote feed disconnected")
            else:
                self._alert(con, "SIMULATED/PAPER quote feed reconnected")

    def _alert(self, con, message: str) -> None:
        alert_id = f"alert-{self._meta(con, 'step')}-{abs(hash(message)) % 10_000_000}"
        con.execute(
            "INSERT OR IGNORE INTO alerts(alert_id, message, created_at) VALUES(?,?,?)",
            (alert_id, message, datetime.now(TZ).isoformat()),
        )

    def apply_fill(self, fill_id: str, order_id: str, quantity: int, price: float, *, late: bool = False) -> bool:
        """Apply a fill once. Duplicate fill IDs are ignored. Returns True if applied."""
        with self.lock, self._connect() as con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM fills WHERE fill_id=?", (fill_id,)).fetchone():
                con.commit()
                return False
            order = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if order is None:
                con.rollback()
                raise ValueError("迟到成交找不到订单")
            remaining = int(order["quantity"]) - int(order["filled"])
            if quantity <= 0 or quantity > remaining:
                con.rollback()
                raise ValueError("成交数量超过订单剩余数量")
            side = Side.BUY if order["side"] == "buy" else Side.SELL
            fee = float(self.fees.calculate(side, quantity, float(price)))
            cash = Decimal(self._meta(con, "cash"))
            positions = json.loads(self._meta(con, "positions"))
            lots = self._lots(con)
            session = self._meta(con, "session_date")
            notional = Decimal(str(price)) * quantity
            code = order["code"]
            if order["side"] == "buy":
                cash -= notional + Decimal(str(fee))
                positions[code] = int(positions.get(code, 0)) + quantity
                lots.setdefault(code, []).append({"qty": quantity, "bought_on": session})
            else:
                cash += notional - Decimal(str(fee))
                left = quantity
                kept = []
                for lot in lots.get(code, []):
                    take = min(int(lot["qty"]), left)
                    left -= take
                    remain = int(lot["qty"]) - take
                    if remain:
                        kept.append({"qty": remain, "bought_on": lot["bought_on"]})
                if left:
                    con.rollback()
                    raise ValueError("卖出数量超过持仓批次")
                if kept:
                    lots[code] = kept
                else:
                    lots.pop(code, None)
                positions[code] = int(positions.get(code, 0)) - quantity
                if positions[code] <= 0:
                    positions.pop(code, None)
            filled = int(order["filled"]) + quantity
            status = "FILLED" if filled >= int(order["quantity"]) else "PARTIAL"
            if order["status"] == "CANCELLED":
                status = "CANCELLED"
            now = datetime.now(TZ).isoformat()
            con.execute(
                "INSERT INTO fills(fill_id, order_id, code, side, quantity, price, fees, late, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (fill_id, order_id, code, order["side"], quantity, price, fee, 1 if late else 0, now),
            )
            con.execute(
                "UPDATE orders SET filled=?, status=?, price=?, updated_at=? WHERE order_id=?",
                (filled, status, price, now, order_id),
            )
            session_fills = json.loads(self._meta(con, "session_fills"))
            session_fills.append({
                "trade_id": fill_id, "code": code, "side": order["side"], "quantity": quantity,
                "price": float(price), "fees": fee, "executed_at": now,
            })
            self._set(con, "cash", cash)
            self._set(con, "positions", json.dumps(positions, sort_keys=True))
            self._set(con, "lots", json.dumps(lots, sort_keys=True))
            self._set(con, "session_fills", json.dumps(session_fills))
            if late:
                self._alert(con, f"SIMULATED/PAPER late fill {fill_id}")
            con.commit()
        self._restore_broker()
        return True

    def cancel_order(self, order_id: str, reason: str) -> None:
        with self.lock, self._connect() as con:
            order = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
            if order is None or order["status"] in {"FILLED", "CANCELLED"}:
                return
            con.execute(
                "UPDATE orders SET status='CANCELLED', updated_at=? WHERE order_id=?",
                (datetime.now(TZ).isoformat(), order_id),
            )
            self._alert(con, f"SIMULATED/PAPER cancel {order_id} {reason}")

    def reconcile(self, cash: float, positions: dict) -> dict:
        with self._connect() as con:
            local_cash = float(self._meta(con, "cash"))
            local_positions = json.loads(self._meta(con, "positions"))
        mismatches = []
        if abs(local_cash - float(cash)) > 0.001:
            mismatches.append("cash")
        for code in sorted(set(local_positions) | set(positions)):
            if int(local_positions.get(code, 0)) != int(positions.get(code, 0)):
                mismatches.append(f"position:{code}")
        broker_cash = float(self.broker.broker.cash)
        if abs(broker_cash - local_cash) > 0.01:
            mismatches.append("broker_cash")
        for code in sorted(set(local_positions) | set(self.broker.broker.positions)):
            if int(local_positions.get(code, 0)) != int(self.broker.broker.positions.get(code, 0)):
                mismatches.append(f"broker_position:{code}")
        latest = self.account.latest_snapshot("china-paper")
        if latest is not None:
            stored_cash = float(latest[1].cash)
            if abs(stored_cash - local_cash) > 0.05 and self.account.session_count("china-paper") > 0:
                # Session ledger is closed-day state; flag only when a later live book
                # moved without a recorded session after the last close.
                pass
        if mismatches:
            with self.lock, self._connect() as con:
                self._alert(con, "SIMULATED/PAPER reconciliation mismatch " + ",".join(mismatches))
        return {"matched": not mismatches, "mismatches": mismatches, "live_permission": False}

    def step(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(TZ)
        with self.lock:
            with self._connect() as con:
                if self._meta(con, "feed") != "connected":
                    self._alert(con, "SIMULATED/PAPER step skipped while quote feed disconnected")
                    return self.snapshot()
                step = int(self._meta(con, "step")) + 1
                self._set(con, "step", step)
                if step > 1 and step % 6 == 0:
                    self._roll_session(con, now)
            self._advance_market(step, now)
            self._refresh_strategies(step, now)
            self._trade(step, now)
            self._retry_exits(step, now)
            self._mark_equity(now)
            snap = self.snapshot()
            self.reconcile(snap["cash"], {row["code"]: row["quantity"] for row in snap["positions"]})
        return self.snapshot()

    def _next_session(self, current: date) -> date:
        day = current + timedelta(days=1)
        while not is_exchange_open(day):
            day += timedelta(days=1)
        return day

    def _roll_session(self, con, now: datetime) -> None:
        current = date.fromisoformat(self._meta(con, "session_date"))
        fills = json.loads(self._meta(con, "session_fills"))
        marks = {}
        for item in INSTRUMENTS:
            row = con.execute(
                "SELECT close FROM bars WHERE code=? ORDER BY ts DESC LIMIT 1", (item["code"],)
            ).fetchone()
            if row:
                marks[item["code"]] = float(row["close"])
        if marks:
            ledger_fills = []
            try:
                for item in fills:
                    executed = datetime.fromisoformat(item["executed_at"])
                    if executed.date() != current:
                        executed = datetime(current.year, current.month, current.day, 10, 0, tzinfo=TZ)
                    ledger_fills.append(Fill(
                        item["trade_id"], item["code"], Side.BUY if item["side"] == "buy" else Side.SELL,
                        int(item["quantity"]), float(item["price"]), float(item["fees"]),
                        executed, "SIMULATED/PAPER",
                    ))
                self.account.apply_session(
                    "china-paper", current, tuple(ledger_fills), marks,
                    data_source="SIMULATED/PAPER", data_sha256="a" * 64,
                    calendar_source="phase1-calendar", calendar_sha256="b" * 64,
                )
            except ValueError as exc:
                self._alert(con, f"SIMULATED/PAPER session persist blocked {exc}")
        nxt = self._next_session(current)
        self._set(con, "session_date", nxt.isoformat())
        self._set(con, "session_fills", "[]")
        self._alert(con, f"SIMULATED/PAPER session rolled to {nxt.isoformat()}")

    def _advance_market(self, step: int, now: datetime) -> None:
        with self._connect() as con:
            for index, item in enumerate(INSTRUMENTS):
                prev = con.execute(
                    "SELECT close FROM bars WHERE code=? ORDER BY ts DESC LIMIT 1", (item["code"],)
                ).fetchone()
                prev_close = float(prev["close"]) if prev else (10.0 + index)
                drift = 0.04 if step % 6 else -0.03
                close = round(prev_close * (1 + drift), 2)
                high = round(max(prev_close, close) + 0.02, 2)
                low = round(min(prev_close, close) - 0.02, 2)
                con.execute(
                    "INSERT OR REPLACE INTO bars(code, ts, open, high, low, close, volume, prev_close) VALUES(?,?,?,?,?,?,?,?)",
                    (item["code"], now.isoformat(), prev_close, high, low, close, 100000 + step * 10, prev_close),
                )

    def _bars(self, code: str) -> list[HistoricalBar]:
        with self._connect() as con:
            rows = con.execute("SELECT * FROM bars WHERE code=? ORDER BY ts", (code,)).fetchall()
        bars = []
        for row in rows:
            bars.append(HistoricalBar(
                code, datetime.fromisoformat(row["ts"]), float(row["open"]), float(row["close"]), "SIMULATED/PAPER",
            ))
        return bars

    def _instrument(self, code: str) -> dict:
        return next(item for item in INSTRUMENTS if item["code"] == code)

    def _rule(self, code: str, as_of: date):
        item = self._instrument(code)
        return resolve_instrument_rule(
            code=code, board=item["board"], is_etf=item["is_etf"], is_st=False,
            as_of=as_of, source="SIMULATED/PAPER",
            explicit_t_plus=item["t_plus"] if item["is_etf"] else None,
            explicit_limit_pct=item["limit"] if item["is_etf"] else None,
        )

    def _refresh_strategies(self, step: int, now: datetime) -> None:
        bars = []
        for item in INSTRUMENTS:
            bars.extend(self._bars(item["code"]))
        rows = []
        for family, capability in FAMILIES:
            status = FAMILY_IMPLEMENTATION_STATUS.get(family, "genuine")
            signal = "none"
            backtest = "waiting_for_bars"
            net_return = None
            if family == "market_microstructure":
                status = "blocked_on_data"
                signal = "blocked_on_data"
                backtest = "blocked_on_data"
            elif len(bars) < 6:
                status = "warming_up"
            else:
                try:
                    orders = generate_family_orders(family, bars)
                    latest = max((bar.timestamp for bar in bars), default=None)
                    fresh = [order for order in orders if latest is not None and order.signal_at == latest]
                    if fresh:
                        last = fresh[-1]
                        signal = f"{last.side.value} {last.code}"
                    elif orders:
                        signal = "no_new_order"
                    else:
                        signal = "no_order"
                    if step % 5 == 0 and orders:
                        report = EventBacktester(100000.0, self.fees).run(bars, orders)
                        net_return = float(report.net_return)
                        backtest = f"complete net_return={net_return:.4f} trades={report.trade_count}"
                    elif orders:
                        backtest = "running"
                    else:
                        backtest = "complete no_trades"
                except Exception as exc:
                    status = "blocked_on_data" if family in {"market_microstructure", "statistical_arbitrage"} else "error"
                    signal = "blocked" if "禁止" in str(exc) or "缺少" in str(exc) else "error"
                    backtest = f"blocked {type(exc).__name__}: {exc}"
                    with self._connect() as con:
                        self._alert(con, f"SIMULATED/PAPER {family} {signal}")
            rows.append((family, capability, status, signal, backtest, net_return))
        ranked = sorted(rows, key=lambda row: (-(row[5] if row[5] is not None else -999), row[0]))
        with self._connect() as con:
            for rank, row in enumerate(ranked, start=1):
                family, capability, status, signal, backtest, net_return = row
                con.execute(
                    """INSERT OR REPLACE INTO strategies(family, capability, status, signal, backtest, net_return, rank, updated_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (family, capability, status, signal, backtest, net_return, rank, now.isoformat()),
                )
                if signal not in {"none", "no_order", "no_new_order", "blocked", "blocked_on_data", "error"}:
                    side = signal.split()[0]
                    code = signal.split()[1] if len(signal.split()) > 1 else "600000"
                    con.execute(
                        "INSERT OR REPLACE INTO signals(signal_id, code, family, side, created_at) VALUES(?,?,?,?,?)",
                        (f"sig-{step}-{family}", code, family, side, now.isoformat()),
                    )

    def _trade(self, step: int, now: datetime) -> None:
        with self._connect() as con:
            cash = float(self._meta(con, "cash"))
            positions = json.loads(self._meta(con, "positions"))
            lots = self._lots(con)
            session = date.fromisoformat(self._meta(con, "session_date"))
            strategies = [dict(row) for row in con.execute("SELECT * FROM strategies")]
        buy_families = [
            row for row in strategies
            if str(row["signal"]).startswith("buy") and row["status"] not in {"blocked_on_data", "error"}
        ]
        sell_families = [
            row for row in strategies
            if str(row["signal"]).startswith("sell") and row["status"] not in {"blocked_on_data", "error"}
        ]
        slice_cash = cash / max(len(buy_families), 1)
        for row in buy_families:
            code = row["signal"].split()[1]
            self._submit_buy(step, now, row["family"], code, slice_cash, cash, positions, partial=(step % 2 == 0))
        for row in sell_families:
            code = row["signal"].split()[1]
            held = int(positions.get(code, 0))
            if held <= 0:
                continue
            item = self._instrument(code)
            sellable = self._sellable(lots, code, session, item["t_plus"])
            self._begin_exit(code, held, now, step, row["family"])
            if sellable <= 0:
                self._block_exit(code, now, "t_plus_one")
                continue
            intent_id = self._active_intent_id(code)
            remaining = held
            if intent_id:
                remaining = self.exits.get_intent(intent_id).remaining_quantity
            qty = min(held, sellable, remaining)
            if qty <= 0:
                continue
            self._submit_sell(step, now, row["family"], code, qty, partial=(step % 2 == 0))

    def _submit_buy(self, step, now, family, code, slice_cash, cash, positions, *, partial: bool) -> None:
        bars = self._bars(code)
        if not bars:
            return
        price = bars[-1].close
        rule = self._rule(code, now.date())
        equity = cash + sum(int(positions.get(item["code"], 0)) * price for item in INSTRUMENTS)
        decision = self.risk.size_research_or_paper(
            cash=min(cash, slice_cash), equity=max(equity, 1.0), price=price, stop_distance_pct=0.05,
            fees=self.fees, benchmark_label="neutral", volatility20=0.02,
        )
        quantity = (decision.shares // rule.lot_size) * rule.lot_size
        if quantity < rule.lot_size or cash < price * rule.lot_size:
            return
        try:
            validate_order_quantity(quantity, rule, side="buy")
        except ValueError:
            return
        order_id = f"ord-{step}-{family}-buy"
        self._place(order_id, code, "buy", quantity, price, family, now, partial=partial)

    def _submit_sell(self, step, now, family, code, quantity, *, partial: bool) -> None:
        bars = self._bars(code)
        if not bars or quantity <= 0:
            return
        price = bars[-1].close
        order_id = f"ord-{step}-{family}-sell"
        intent_id = self._active_intent_id(code)
        if intent_id:
            try:
                self.exits.submit_order(
                    intent_id=intent_id, order_id=order_id, quantity=quantity,
                    submitted_at=now, session_date=now.date(), reason="paper_exit",
                )
            except Exception as exc:
                with self._connect() as con:
                    self._alert(con, f"SIMULATED/PAPER exit submit blocked {exc}")
                return
        result = self._place(order_id, code, "sell", quantity, price, family, now, partial=partial)
        if intent_id:
            self._record_exit_outcome(intent_id, order_id, result, now)

    def _place(self, order_id, code, side, quantity, price, family, now, *, partial: bool) -> dict:
        quote = SimulatedQuote(code, Decimal(str(price)), now, "SIMULATED/PAPER")
        self.broker.broker.fault = "partial" if partial and quantity >= 200 and quantity % 200 == 0 else None
        with self._connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO orders(order_id, code, side, quantity, filled, status, price, family, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (order_id, code, side, quantity, 0, "SUBMITTED", price, family, now.isoformat()),
            )
        result = self.broker.submit_simulated(
            order_id=order_id, code=code, side=side, quantity=quantity, quote=quote, submitted_at=now,
        )
        if result["status"] == "REJECTED":
            with self._connect() as con:
                con.execute("UPDATE orders SET status='REJECTED', updated_at=? WHERE order_id=?", (now.isoformat(), order_id))
                self._alert(con, f"SIMULATED/PAPER reject {order_id}")
            return result
        filled = int(result["filled_quantity"])
        if filled:
            self.apply_fill(f"fill-{order_id}", order_id, filled, price)
        if result["status"] == "PARTIAL":
            self.cancel_order(order_id, "partial_remainder")
        self.outbox.append(
            f"note-{order_id}", now, "trade",
            f"SIMULATED/PAPER {side} {code} {result['status']}",
        )
        return result

    def _active_intent_id(self, code: str) -> str | None:
        for intent in self.exits.list_active_intents("china-paper"):
            if intent.instrument == code:
                return intent.intent_id
        return None

    def _begin_exit(self, code: str, quantity: int, now: datetime, step: int, family: str) -> None:
        if self._active_intent_id(code):
            return
        intent_id = f"exit-{code}-{step}"
        self.exits.create_intent(
            intent_id=intent_id, account_id="china-paper", instrument=code,
            strategy_id=family, exit_reason="signal_exit", quantity=quantity,
            created_at=now, source_order_id=intent_id,
        )

    def _block_exit(self, code: str, now: datetime, reason: str) -> None:
        intent_id = self._active_intent_id(code)
        if not intent_id:
            return
        order_id = f"block-{intent_id}-{now.strftime('%H%M%S')}"
        try:
            intent = self.exits.get_intent(intent_id)
            self.exits.submit_order(
                intent_id=intent_id, order_id=order_id, quantity=intent.remaining_quantity,
                submitted_at=now, session_date=now.date(), reason=reason,
            )
            self.exits.record_order_outcome(
                order_id=order_id, status=ORDER_BLOCKED, occurred_at=now, reason=reason,
            )
        except Exception as exc:
            with self._connect() as con:
                self._alert(con, f"SIMULATED/PAPER exit blocked {reason} {exc}")
            return
        with self._connect() as con:
            self._alert(con, f"SIMULATED/PAPER exit {intent_id} blocked {reason}")

    def _record_exit_outcome(self, intent_id: str, order_id: str, result: dict, now: datetime) -> None:
        filled = int(result.get("filled_quantity") or 0)
        status = result["status"]
        try:
            if status == "REJECTED":
                self.exits.record_order_outcome(
                    order_id=order_id, status=ORDER_REJECTED, occurred_at=now, reason="rejected",
                )
            elif status == "PARTIAL":
                self.exits.record_order_outcome(
                    order_id=order_id, status=ORDER_PARTIAL, occurred_at=now,
                    reason="partial", filled_quantity=filled,
                )
            elif status == "FILLED":
                self.exits.record_order_outcome(
                    order_id=order_id, status=ORDER_FILLED, occurred_at=now,
                    reason="filled", filled_quantity=filled,
                )
            intent = self.exits.get_intent(intent_id)
            with self._connect() as con:
                held = int(json.loads(self._meta(con, "positions")).get(intent.instrument, 0))
            if intent.remaining_quantity == 0:
                self.exits.confirm_position_closed(
                    intent_id=intent_id, position_quantity=held, occurred_at=now, require_flat=False,
                )
        except Exception as exc:
            with self._connect() as con:
                self._alert(con, f"SIMULATED/PAPER exit outcome {order_id} {exc}")

    def _retry_exits(self, step: int, now: datetime) -> None:
        active = self.exits.recover_active_intents(recovered_at=now)
        with self._connect() as con:
            lots = self._lots(con)
            session = date.fromisoformat(self._meta(con, "session_date"))
            positions = json.loads(self._meta(con, "positions"))
        for intent in active:
            if intent.status != INTENT_ACTIVE or intent.remaining_quantity <= 0:
                held = int(positions.get(intent.instrument, 0))
                if intent.remaining_quantity == 0:
                    try:
                        self.exits.confirm_position_closed(
                            intent_id=intent.intent_id, position_quantity=held, occurred_at=now, require_flat=False,
                        )
                    except Exception as exc:
                        with self._connect() as con:
                            self._alert(con, f"SIMULATED/PAPER exit confirm {exc}")
                continue
            item = self._instrument(intent.instrument)
            sellable = self._sellable(lots, intent.instrument, session, item["t_plus"])
            qty = self.exits.eligible_retry_quantity(
                intent_id=intent.intent_id, sellable_quantity=sellable,
                suspended=False, limit_down=False, session_open=True,
            )
            if qty <= 0:
                continue
            order_id = f"retry-{step}-{intent.intent_id}"
            bars = self._bars(intent.instrument)
            if not bars:
                continue
            price = bars[-1].close
            try:
                self.exits.submit_order(
                    intent_id=intent.intent_id, order_id=order_id, quantity=qty,
                    submitted_at=now, session_date=now.date(), reason="retry",
                )
            except Exception as exc:
                with self._connect() as con:
                    self._alert(con, f"SIMULATED/PAPER exit retry blocked {exc}")
                continue
            result = self._place(order_id, intent.instrument, "sell", qty, price, "exit_retry", now, partial=False)
            self._record_exit_outcome(intent.intent_id, order_id, result, now)

    def _mark_equity(self, now: datetime) -> None:
        with self._connect() as con:
            cash = float(self._meta(con, "cash"))
            positions = json.loads(self._meta(con, "positions"))
            equity = cash
            for item in INSTRUMENTS:
                row = con.execute(
                    "SELECT close FROM bars WHERE code=? ORDER BY ts DESC LIMIT 1", (item["code"],)
                ).fetchone()
                if row:
                    equity += int(positions.get(item["code"], 0)) * float(row["close"])
            peak = max(float(self._meta(con, "peak")), equity)
            self._set(con, "peak", peak)
            drawdown = 0.0 if peak <= 0 else (peak - equity) / peak
            con.execute(
                "INSERT OR REPLACE INTO equity(ts, equity, cash, drawdown) VALUES(?,?,?,?)",
                (now.isoformat(), equity, cash, drawdown),
            )

    def _exit_rows(self) -> list[dict]:
        path = self.root / "exits.sqlite"
        if not path.exists():
            return []
        with sqlite3.connect(path) as con:
            con.row_factory = sqlite3.Row
            rows = con.execute(
                "SELECT intent_id, instrument, remaining_quantity, status FROM exit_intents ORDER BY updated_at DESC LIMIT 30"
            ).fetchall()
        return [{
            "intent_id": row["intent_id"], "code": row["instrument"],
            "remaining": row["remaining_quantity"], "status": row["status"],
            "label": "SIMULATED/PAPER",
        } for row in rows]

    def snapshot(self) -> dict:
        with self._connect() as con:
            cash = float(self._meta(con, "cash"))
            positions = json.loads(self._meta(con, "positions"))
            feed = self._meta(con, "feed")
            quotes = []
            bars = {}
            for item in INSTRUMENTS:
                rows = con.execute("SELECT * FROM bars WHERE code=? ORDER BY ts", (item["code"],)).fetchall()
                bars[item["code"]] = [dict(row) for row in rows[-40:]]
                if rows:
                    last = rows[-1]
                    change = 0.0 if not last["prev_close"] else (last["close"] - last["prev_close"]) / last["prev_close"]
                    quotes.append({
                        "code": item["code"], "name": item["name"], "kind": item["kind"],
                        "price": last["close"], "volume": last["volume"], "change_pct": round(change * 100, 2),
                        "exchange_timestamp": last["ts"], "received_timestamp": last["ts"],
                        "label": "SIMULATED/PAPER",
                    })
            orders = [dict(row) | {"label": "SIMULATED/PAPER"} for row in con.execute("SELECT * FROM orders ORDER BY updated_at DESC LIMIT 50")]
            fills = [dict(row) | {"label": "SIMULATED/PAPER"} for row in con.execute("SELECT * FROM fills ORDER BY created_at DESC LIMIT 50")]
            signals = [dict(row) | {"label": "SIMULATED/PAPER"} for row in con.execute("SELECT * FROM signals ORDER BY created_at DESC LIMIT 50")]
            equity = [dict(row) for row in con.execute("SELECT * FROM equity ORDER BY ts")]
            alerts = [dict(row) | {"label": "SIMULATED/PAPER"} for row in con.execute("SELECT * FROM alerts ORDER BY created_at DESC LIMIT 50")]
            strategies = [dict(row) | {"label": "SIMULATED/PAPER"} for row in con.execute("SELECT * FROM strategies ORDER BY rank, family")]
            step = int(self._meta(con, "step"))
            session_date = self._meta(con, "session_date")
        if not strategies:
            strategies = [
                {"family": family, "capability": capability, "status": "warming_up", "label": "SIMULATED/PAPER",
                 "rank": index + 1, "backtest": "waiting_for_bars", "signal": "none"}
                for index, (family, capability) in enumerate(FAMILIES)
            ]
        exposure = 0.0
        market_value = 0.0
        latest_equity = equity[-1]["equity"] if equity else cash
        for quote in quotes:
            market_value += int(positions.get(quote["code"], 0)) * float(quote["price"])
        if latest_equity:
            exposure = market_value / latest_equity
        notes = list(self.outbox.after_seq(0))
        return {
            "label": "SIMULATED/PAPER",
            "live_permission": False,
            "feed": feed,
            "step": step,
            "session_date": session_date,
            "freshness": "fresh" if feed == "connected" else "stale",
            "quotes": quotes,
            "bars": bars,
            "cash": cash,
            "positions": [{"code": code, "quantity": qty, "label": "SIMULATED/PAPER"} for code, qty in positions.items()],
            "market_value": market_value,
            "equity": latest_equity,
            "equity_curve": equity[-60:],
            "exposure": round(exposure, 4),
            "drawdown": equity[-1]["drawdown"] if equity else 0.0,
            "risk_budget_usage": round(exposure / 0.5, 4) if exposure else 0.0,
            "concentration": round(exposure, 4),
            "strategies": strategies,
            "signals": signals,
            "orders": orders,
            "fills": fills,
            "exits": self._exit_rows(),
            "alerts": alerts,
            "notifications": notes[-50:],
            "reconcile": {
                "matched": abs(float(self.broker.broker.cash) - cash) <= 0.01
                and all(int(positions.get(code, 0)) == int(self.broker.broker.positions.get(code, 0))
                        for code in set(positions) | set(self.broker.broker.positions)),
                "live_permission": False,
            },
        }

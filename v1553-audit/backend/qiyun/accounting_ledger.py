"""Persistent paper accounting ledger for A-share/ETF fills.

Single-database SQLite reference implementation. It is not a broker adapter,
settlement engine, tax engine, or production HA ledger. Confirmed paper fills,
cash movements, FIFO lots, and append-only events commit atomically.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3


def _dec(value: object, name: str, *, positive: bool = False, nonnegative: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name}必须为有限数值")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{name}必须为有限数值") from None
    if not result.is_finite() or (positive and result <= 0) or (nonnegative and result < 0):
        raise ValueError(f"{name}数值范围无效")
    return result


def _identifier(value: object, name: str) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > 128
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name}不能为空、不得含控制字符且长度不得超过128")
    return value.strip()


@dataclass(frozen=True)
class AccountingSnapshot:
    account_id: str
    cash: Decimal
    positions: dict[str, int]
    realized_pnl: Decimal
    cost_basis: Decimal


class PersistentPaperAccountingLedger:
    """Durable paper ledger; every fill is exactly-once by fill_id."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        self.database = str(database)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("timeout必须为有限正数且不超过300秒")
        try:
            timeout_value = float(timeout)
        except (OverflowError, TypeError, ValueError):
            raise ValueError("timeout必须为有限正数且不超过300秒") from None
        if not math.isfinite(timeout_value) or not 0 < timeout_value <= 300:
            raise ValueError("timeout必须为有限正数且不超过300秒")
        self.timeout = timeout_value
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._session() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS accounting_accounts(
                account_id TEXT PRIMARY KEY, initial_cash TEXT NOT NULL,
                cash TEXT NOT NULL, realized_pnl TEXT NOT NULL DEFAULT '0',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS accounting_lots(
                lot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounting_accounts(account_id),
                instrument TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0),
                unit_cost TEXT NOT NULL, bought_on TEXT NOT NULL,
                source_fill_id TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE INDEX IF NOT EXISTS accounting_lots_fifo ON accounting_lots(account_id,instrument,bought_on,created_at,lot_id);
            CREATE TABLE IF NOT EXISTS accounting_fills(
                fill_id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounting_accounts(account_id),
                instrument TEXT NOT NULL, side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
                quantity INTEGER NOT NULL CHECK(quantity>0), price TEXT NOT NULL, fees TEXT NOT NULL,
                executed_at TEXT NOT NULL, payload_sha256 TEXT NOT NULL, realized_pnl TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS accounting_events(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                fill_id TEXT, event_type TEXT NOT NULL, payload TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TRIGGER IF NOT EXISTS accounting_fills_no_update BEFORE UPDATE ON accounting_fills
            BEGIN SELECT RAISE(ABORT,'accounting fills are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS accounting_fills_no_delete BEFORE DELETE ON accounting_fills
            BEGIN SELECT RAISE(ABORT,'accounting fills are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS accounting_events_no_update BEFORE UPDATE ON accounting_events
            BEGIN SELECT RAISE(ABORT,'accounting events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS accounting_events_no_delete BEFORE DELETE ON accounting_events
            BEGIN SELECT RAISE(ABORT,'accounting events are append-only'); END;
            """)

    @contextmanager
    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        try:
            yield db
        finally:
            db.close()

    def open_account(self, account_id: str, initial_cash: object) -> None:
        aid = _identifier(account_id, "account_id")
        cash = _dec(initial_cash, "initial_cash", positive=True)
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT initial_cash FROM accounting_accounts WHERE account_id=?", (aid,)).fetchone()
            if row:
                if Decimal(row['initial_cash']) != cash:
                    db.rollback(); raise ValueError("账户已存在且初始现金不一致")
                db.commit(); return
            db.execute("INSERT INTO accounting_accounts(account_id,initial_cash,cash) VALUES(?,?,?)", (aid,str(cash),str(cash)))
            db.execute("INSERT INTO accounting_events(account_id,event_type,payload) VALUES(?,?,?)", (aid,"ACCOUNT_OPENED",json.dumps({"initial_cash":str(cash)},sort_keys=True)))
            db.commit()

    def apply_fill(self, *, account_id: str, fill_id: str, instrument: str, side: str,
                   quantity: int, price: object, fees: object, executed_at: datetime,
                   buy_lot_size: int = 100) -> Decimal:
        """Blocked legacy write API;现金/持仓成交只能由统一事务协调器入账。"""
        raise PermissionError("独立会计成交写入已封闭；必须通过UnifiedFillCoordinator.post_fill")
    def snapshot(self, account_id: str) -> AccountingSnapshot:
        aid = _identifier(account_id,"account_id")
        with self._session() as db:
            acct = db.execute("SELECT * FROM accounting_accounts WHERE account_id=?",(aid,)).fetchone()
            if not acct: raise KeyError("账户不存在")
            rows = db.execute("SELECT instrument,quantity,unit_cost FROM accounting_lots WHERE account_id=? ORDER BY instrument,bought_on,created_at,lot_id",(aid,)).fetchall()
            positions: dict[str, int] = {}
            cost_basis = Decimal('0')
            for row in rows:
                positions[row['instrument']] = positions.get(row['instrument'], 0) + row['quantity']
                cost_basis += Decimal(row['unit_cost']) * row['quantity']
            return AccountingSnapshot(aid,Decimal(acct['cash']),positions,Decimal(acct['realized_pnl']),cost_basis)

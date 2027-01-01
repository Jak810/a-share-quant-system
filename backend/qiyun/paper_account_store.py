"""Durable SQLite PAPER account ledger with atomic, idempotent daily sessions.

This is an accounting/persistence primitive. It does not generate signals, infer
fills, certify market-data authority, connect to brokers, or submit orders.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Mapping, Sequence

from .ledger import Fill, LedgerSnapshot, Lot, PaperLedger, Side


_HEX = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class PaperSessionResult:
    account_id: str
    session_date: date
    snapshot: LedgerSnapshot
    inserted_fills: int
    idempotent_replay: bool
    payload_sha256: str


class SQLitePaperAccount:
    """One or more isolated PAPER accounts in a durable SQLite database."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=30000")
        return con

    def _initialize(self) -> None:
        with self._connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript("""
                CREATE TABLE IF NOT EXISTS paper_accounts (
                    account_id TEXT PRIMARY KEY,
                    initial_cash REAL NOT NULL CHECK(initial_cash > 0),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS paper_fills (
                    trade_id TEXT NOT NULL,
                    account_id TEXT NOT NULL REFERENCES paper_accounts(account_id),
                    session_date TEXT NOT NULL,
                    code TEXT NOT NULL,
                    side TEXT NOT NULL CHECK(side IN ('buy','sell')),
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    price REAL NOT NULL CHECK(price > 0),
                    fees REAL NOT NULL CHECK(fees >= 0),
                    executed_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    realized_pnl REAL NOT NULL,
                    PRIMARY KEY(account_id, trade_id)
                );
                CREATE INDEX IF NOT EXISTS idx_paper_fills_account_date
                    ON paper_fills(account_id, session_date);
                CREATE TABLE IF NOT EXISTS paper_lots (
                    lot_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id TEXT NOT NULL REFERENCES paper_accounts(account_id),
                    code TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity > 0),
                    unit_cost REAL NOT NULL CHECK(unit_cost > 0),
                    bought_on TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_paper_lots_account
                    ON paper_lots(account_id);
                CREATE TABLE IF NOT EXISTS paper_sessions (
                    account_id TEXT NOT NULL REFERENCES paper_accounts(account_id),
                    session_date TEXT NOT NULL,
                    data_source TEXT NOT NULL,
                    data_sha256 TEXT NOT NULL,
                    calendar_source TEXT NOT NULL,
                    calendar_sha256 TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    cash REAL NOT NULL,
                    market_value REAL NOT NULL,
                    total_asset REAL NOT NULL,
                    realized_pnl REAL NOT NULL,
                    unrealized_pnl REAL NOT NULL,
                    positions_json TEXT NOT NULL,
                    marks_json TEXT NOT NULL,
                    inserted_fills INTEGER NOT NULL,
                    PRIMARY KEY(account_id, session_date)
                );
            """)

    @staticmethod
    def _nonempty(value: object, label: str, max_length: int = 128) -> str:
        if (not isinstance(value, str) or not value or value != value.strip()
                or len(value) > max_length
                or any(ord(c) < 32 or ord(c) == 127 for c in value)):
            raise ValueError(f"{label}必须为规范化非空字符串")
        return value

    @staticmethod
    def _digest(value: object, label: str) -> str:
        if not isinstance(value, str) or _HEX.fullmatch(value) is None:
            raise ValueError(f"{label}必须为64位小写SHA-256")
        return value

    @staticmethod
    def _marks(marks: Mapping[str, float]) -> dict[str, float]:
        if not isinstance(marks, Mapping):
            raise ValueError("收盘估值marks必须为映射")
        normalized: dict[str, float] = {}
        for code, value in marks.items():
            if (not isinstance(code, str) or not code or code != code.strip()
                    or len(code) > 32):
                raise ValueError("估值证券代码无效")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"估值价格无效: {code}")
            price = float(value)
            if not math.isfinite(price) or price <= 0:
                raise ValueError(f"估值价格必须为有限正数: {code}")
            normalized[code] = price
        return dict(sorted(normalized.items()))

    @staticmethod
    def _fill_payload(fill: Fill) -> dict:
        return {
            "trade_id": fill.trade_id, "code": fill.code, "side": fill.side.value,
            "quantity": fill.quantity, "price": fill.price, "fees": fill.fees,
            "executed_at": fill.executed_at.isoformat(), "source": fill.source,
        }

    def create_account(self, account_id: str, initial_cash: float) -> None:
        self._nonempty(account_id, "account_id", 64)
        # Delegate finite/positive validation to the canonical ledger.
        ledger = PaperLedger(initial_cash)
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            existing = con.execute(
                "SELECT initial_cash FROM paper_accounts WHERE account_id=?",
                (account_id,),
            ).fetchone()
            if existing:
                if float(existing["initial_cash"]) != ledger.initial_cash:
                    raise ValueError("账户已存在且初始资金不一致")
                con.commit()
                return
            con.execute(
                "INSERT INTO paper_accounts(account_id,initial_cash,created_at) VALUES(?,?,?)",
                (account_id, ledger.initial_cash, datetime.now().astimezone().isoformat()),
            )
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _load_ledger(self, con: sqlite3.Connection, account_id: str,
                     initial_cash: float) -> PaperLedger:
        ledger = PaperLedger(initial_cash)
        rows = con.execute(
            "SELECT * FROM paper_fills WHERE account_id=? ORDER BY rowid",
            (account_id,),
        ).fetchall()
        fills = []
        realized = 0.0
        for row in rows:
            fill = Fill(
                row["trade_id"], row["code"], Side(row["side"]), row["quantity"],
                row["price"], row["fees"], datetime.fromisoformat(row["executed_at"]),
                row["source"],
            )
            fills.append(fill)
            realized += float(row["realized_pnl"])
        lots = con.execute(
            "SELECT code,quantity,unit_cost,bought_on FROM paper_lots "
            "WHERE account_id=? ORDER BY lot_id", (account_id,),
        ).fetchall()
        ledger.lots = [
            Lot(row["code"], row["quantity"], row["unit_cost"],
                date.fromisoformat(row["bought_on"])) for row in lots
        ]
        ledger.fills = fills
        ledger.applied_trade_ids = {fill.trade_id for fill in fills}
        ledger.realized_pnl = realized
        if fills:
            latest = con.execute(
                "SELECT cash FROM paper_sessions WHERE account_id=? "
                "ORDER BY session_date DESC LIMIT 1", (account_id,),
            ).fetchone()
            if latest is None:
                raise RuntimeError("PAPER账本成交存在但缺少日终快照")
            ledger.cash = float(latest["cash"])
        return ledger

    @staticmethod
    def _snapshot_from_row(row: sqlite3.Row) -> LedgerSnapshot:
        positions = json.loads(row["positions_json"])
        if not isinstance(positions, dict):
            raise RuntimeError("PAPER持仓快照损坏")
        return LedgerSnapshot(
            float(row["cash"]), float(row["market_value"]), float(row["total_asset"]),
            float(row["realized_pnl"]), float(row["unrealized_pnl"]),
            {str(k): int(v) for k, v in positions.items()},
        )

    def apply_session(
        self, account_id: str, session_date: date, fills: Sequence[Fill],
        marks: Mapping[str, float], *, data_source: str, data_sha256: str,
        calendar_source: str, calendar_sha256: str,
    ) -> PaperSessionResult:
        self._nonempty(account_id, "account_id", 64)
        if type(session_date) is not date:
            raise ValueError("session_date必须为date，不得传入datetime")
        data_source = self._nonempty(data_source, "data_source")
        calendar_source = self._nonempty(calendar_source, "calendar_source")
        data_sha256 = self._digest(data_sha256, "data_sha256")
        calendar_sha256 = self._digest(calendar_sha256, "calendar_sha256")
        if not isinstance(fills, (tuple, list)) or any(not isinstance(f, Fill) for f in fills):
            raise ValueError("fills必须为Fill序列")
        if len({f.trade_id for f in fills}) != len(fills):
            raise ValueError("同一日成交trade_id不能重复")
        if any(f.executed_at.date() != session_date for f in fills):
            raise ValueError("成交执行日期必须与模拟交易日一致")
        normalized_marks = self._marks(marks)
        payload = {
            "account_id": account_id, "session_date": session_date.isoformat(),
            "data_source": data_source, "data_sha256": data_sha256,
            "calendar_source": calendar_source, "calendar_sha256": calendar_sha256,
            "fills": [self._fill_payload(f) for f in fills],
            "marks": normalized_marks,
        }
        payload_sha = hashlib.sha256(json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")).hexdigest()

        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            account = con.execute(
                "SELECT initial_cash FROM paper_accounts WHERE account_id=?",
                (account_id,),
            ).fetchone()
            if account is None:
                raise ValueError("PAPER账户不存在，必须先显式创建")
            prior = con.execute(
                "SELECT * FROM paper_sessions WHERE account_id=? AND session_date=?",
                (account_id, session_date.isoformat()),
            ).fetchone()
            if prior is not None:
                if prior["payload_sha256"] != payload_sha:
                    raise ValueError("该交易日已处理但输入摘要不同，拒绝覆盖")
                con.commit()
                return PaperSessionResult(
                    account_id, session_date, self._snapshot_from_row(prior),
                    int(prior["inserted_fills"]), True, payload_sha,
                )

            latest = con.execute(
                "SELECT MAX(session_date) AS last_date FROM paper_sessions WHERE account_id=?",
                (account_id,),
            ).fetchone()["last_date"]
            if latest is not None and session_date.isoformat() <= latest:
                raise ValueError("模拟交易日必须严格递增，禁止回填或乱序处理")

            ledger = self._load_ledger(con, account_id, float(account["initial_cash"]))
            realized_by_id: dict[str, float] = {}
            for fill in fills:
                realized_by_id[fill.trade_id] = ledger.apply(fill)
            snapshot = ledger.snapshot(normalized_marks)
            con.executemany(
                "INSERT INTO paper_fills VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [(
                    f.trade_id, account_id, session_date.isoformat(), f.code,
                    f.side.value, f.quantity, f.price, f.fees,
                    f.executed_at.isoformat(), f.source, realized_by_id[f.trade_id],
                ) for f in fills],
            )
            con.execute("DELETE FROM paper_lots WHERE account_id=?", (account_id,))
            con.executemany(
                "INSERT INTO paper_lots(account_id,code,quantity,unit_cost,bought_on) "
                "VALUES(?,?,?,?,?)",
                [(account_id, lot.code, lot.quantity, lot.unit_cost, lot.bought_on.isoformat())
                 for lot in ledger.lots],
            )
            con.execute(
                "INSERT INTO paper_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    account_id, session_date.isoformat(), data_source, data_sha256,
                    calendar_source, calendar_sha256, payload_sha, snapshot.cash,
                    snapshot.market_value, snapshot.total_asset, snapshot.realized_pnl,
                    snapshot.unrealized_pnl,
                    json.dumps(snapshot.positions, sort_keys=True, separators=(",", ":")),
                    json.dumps(normalized_marks, sort_keys=True, separators=(",", ":")),
                    len(fills),
                ),
            )
            con.commit()
            return PaperSessionResult(
                account_id, session_date, snapshot, len(fills), False, payload_sha,
            )
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def latest_snapshot(self, account_id: str) -> tuple[date, LedgerSnapshot] | None:
        self._nonempty(account_id, "account_id", 64)
        with self._connect() as con:
            row = con.execute(
                "SELECT * FROM paper_sessions WHERE account_id=? "
                "ORDER BY session_date DESC LIMIT 1", (account_id,),
            ).fetchone()
        if row is None:
            return None
        return date.fromisoformat(row["session_date"]), self._snapshot_from_row(row)

    def session_count(self, account_id: str) -> int:
        self._nonempty(account_id, "account_id", 64)
        with self._connect() as con:
            row = con.execute(
                "SELECT COUNT(*) AS n FROM paper_sessions WHERE account_id=?",
                (account_id,),
            ).fetchone()
        return int(row["n"])


    @staticmethod
    def _export_json_value(value):
        """Normalize values to the JSON number representation used by Worker JSON.stringify."""
        if isinstance(value, dict):
            return {str(key): SQLitePaperAccount._export_json_value(item)
                    for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [SQLitePaperAccount._export_json_value(item) for item in value]
        if isinstance(value, float) and math.isfinite(value) and value.is_integer():
            return int(value)
        return value

    def export_package(self, account_id: str, *, max_sessions: int = 90) -> dict:
        """Build a verifiable PAPER import package from persisted ledger sessions.

        This exports existing ledger evidence only; it never invents sessions,
        fills, quotes, or account balances.
        """
        self._nonempty(account_id, "account_id", 64)
        if isinstance(max_sessions, bool) or not isinstance(max_sessions, int) or not 1 <= max_sessions <= 90:
            raise ValueError("max_sessions必须在1到90之间")
        with self._connect() as con:
            account = con.execute(
                "SELECT account_id, initial_cash, created_at FROM paper_accounts WHERE account_id=?",
                (account_id,),
            ).fetchone()
            if account is None:
                raise ValueError("PAPER账户不存在")
            rows = con.execute(
                """SELECT session_date, cash, market_value, total_asset, realized_pnl,
                          unrealized_pnl, positions_json, data_sha256, calendar_sha256,
                          data_source, calendar_source
                   FROM paper_sessions WHERE account_id=?
                   ORDER BY session_date DESC LIMIT ?""",
                (account_id, max_sessions),
            ).fetchall()
        if not rows:
            raise ValueError("PAPER账户尚无已持久化的日终快照，拒绝导出空包")
        sessions = []
        for row in reversed(rows):
            positions_map = json.loads(row["positions_json"])
            if not isinstance(positions_map, dict):
                raise RuntimeError("PAPER持仓快照损坏，拒绝导出")
            positions = []
            for code, quantity in sorted(positions_map.items()):
                normalized_code = str(code)
                if (not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", normalized_code)
                        or isinstance(quantity, bool) or not isinstance(quantity, int)
                        or quantity <= 0):
                    raise RuntimeError("PAPER持仓代码或数量无效，拒绝导出")
                positions.append({"code": normalized_code, "quantity": quantity})
            cash = float(row["cash"])
            market_value = float(row["market_value"])
            total_asset = float(row["total_asset"])
            if not all(math.isfinite(value) for value in
                       (cash, market_value, total_asset, float(row["realized_pnl"]),
                        float(row["unrealized_pnl"]))):
                raise RuntimeError("PAPER快照包含非有限数值，拒绝导出")
            if abs(total_asset - cash - market_value) > 0.02:
                raise RuntimeError("PAPER快照资产合计不平，拒绝导出")
            data_source = row["data_source"]
            calendar_source = row["calendar_source"]
            if (not isinstance(data_source, str) or not data_source.strip()
                    or not isinstance(calendar_source, str) or not calendar_source.strip()
                    or data_source in {"UNSPECIFIED", "SIMULATED/PAPER"}
                    or calendar_source in {"UNSPECIFIED", "phase1-calendar"}
                    or row["data_sha256"] == "a" * 64
                    or row["calendar_sha256"] == "b" * 64):
                raise RuntimeError("旧版PAPER快照缺少可验证的数据来源摘要，拒绝导出")
            self._digest(row["data_sha256"], "行情数据摘要")
            self._digest(row["calendar_sha256"], "交易日历摘要")
            # All exported monetary fields are CNY fen precision. This also
            # keeps Python's JSON number spelling compatible with Worker JSON.stringify.
            sessions.append({
                "session_date": row["session_date"],
                "cash": round(cash, 2),
                "market_value": round(market_value, 2),
                "total_asset": round(total_asset, 2),
                "realized_pnl": round(float(row["realized_pnl"]), 2),
                "unrealized_pnl": round(float(row["unrealized_pnl"]), 2),
                "positions": positions,
                "data_sha256": row["data_sha256"],
                "calendar_sha256": row["calendar_sha256"],
                "data_source": data_source,
                "calendar_source": calendar_source,
            })
        unsigned = {
            "schema_version": 1,
            "environment": "PAPER",
            "account": {
                "account_id": account["account_id"],
                "initial_cash": round(float(account["initial_cash"]), 2),
                "created_at": account["created_at"],
            },
            "sessions": sessions,
        }
        normalized = self._export_json_value(unsigned)
        encoded = json.dumps(
            normalized, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        return {
            **normalized,
            "batch_id": f"paper-{account_id[:48]}-{digest[:16]}",
            "payload_sha256": digest,
        }

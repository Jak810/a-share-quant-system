import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.ledger import Fill, Side
from qiyun.paper_account_store import SQLitePaperAccount

TZ = timezone(timedelta(hours=8))
DAY1 = date(2026, 1, 5)
DAY2 = date(2026, 1, 6)
DATA_SHA = "c" * 64
CAL_SHA = "d" * 64


def fill(trade_id, day, side, quantity, price, fees=5.0):
    return Fill(
        trade_id, "600000.SH", side, quantity, price, fees,
        datetime(day.year, day.month, day.day, 10, 0, tzinfo=TZ),
        "unit-test-execution",
    )


class SQLitePaperAccountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "paper.sqlite3"
        self.store = SQLitePaperAccount(self.path)
        self.store.create_account("paper-main", 100000.0)

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, day, fills=(), marks=None, data_sha=DATA_SHA):
        return self.store.apply_session(
            "paper-main", day, tuple(fills), {} if marks is None else marks,
            data_source="test-bars", data_sha256=data_sha,
            calendar_source="test-calendar", calendar_sha256=CAL_SHA,
        )

    def test_buy_session_persists_cash_position_and_nav(self):
        result = self.apply(
            DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)],
            {"600000.SH": 10.0},
        )
        self.assertFalse(result.idempotent_replay)
        self.assertEqual(result.snapshot.positions, {"600000.SH": 100})
        self.assertAlmostEqual(result.snapshot.cash, 98995.0)
        self.assertAlmostEqual(result.snapshot.total_asset, 99995.0)
        self.assertEqual(self.store.session_count("paper-main"), 1)

    def test_restart_reloads_lots_and_cash_for_next_session(self):
        self.apply(DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)],
                   {"600000.SH": 10.0})
        restarted = SQLitePaperAccount(self.path)
        result = restarted.apply_session(
            "paper-main", DAY2, [fill("sell-1", DAY2, Side.SELL, 100, 11.0)],
            {"600000.SH": 11.0}, data_source="test-bars", data_sha256="c" * 64,
            calendar_source="test-calendar", calendar_sha256=CAL_SHA,
        )
        self.assertEqual(result.snapshot.positions, {})
        self.assertAlmostEqual(result.snapshot.cash, 100090.0)
        self.assertAlmostEqual(result.snapshot.realized_pnl, 90.0)

    def test_same_payload_same_day_is_idempotent(self):
        first = self.apply(DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)],
                           {"600000.SH": 10.0})
        second = self.apply(DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)],
                            {"600000.SH": 10.0})
        self.assertFalse(first.idempotent_replay)
        self.assertTrue(second.idempotent_replay)
        self.assertEqual(first.payload_sha256, second.payload_sha256)
        self.assertAlmostEqual(second.snapshot.cash, 98995.0)
        self.assertEqual(self.store.session_count("paper-main"), 1)

    def test_changed_payload_for_processed_day_is_rejected(self):
        self.apply(DAY1, marks={})
        with self.assertRaisesRegex(ValueError, "输入摘要不同"):
            self.apply(DAY1, marks={"600000.SH": 10.0})

    def test_sessions_must_be_strictly_increasing(self):
        self.apply(DAY2, marks={})
        with self.assertRaisesRegex(ValueError, "严格递增"):
            self.apply(DAY1, marks={})

    def test_failed_fill_rolls_back_entire_session(self):
        with self.assertRaisesRegex(ValueError, "可卖数量不足"):
            self.apply(DAY1, [fill("oversell", DAY1, Side.SELL, 100, 10.0)],
                       {"600000.SH": 10.0})
        self.assertEqual(self.store.session_count("paper-main"), 0)
        self.assertIsNone(self.store.latest_snapshot("paper-main"))

    def test_same_day_buy_cannot_be_sold_under_t_plus_one(self):
        orders = [
            fill("buy-1", DAY1, Side.BUY, 100, 10.0),
            fill("sell-1", DAY1, Side.SELL, 100, 10.0),
        ]
        with self.assertRaisesRegex(ValueError, "可卖数量不足或违反T\+1"):
            self.apply(DAY1, orders, {"600000.SH": 10.0})
        self.assertEqual(self.store.session_count("paper-main"), 0)

    def test_trade_id_cannot_be_reused_on_later_day(self):
        self.apply(DAY1, [fill("same-id", DAY1, Side.BUY, 100, 10.0)],
                   {"600000.SH": 10.0})
        with self.assertRaisesRegex(ValueError, "重复成交\\s*trade_id"):
            self.apply(DAY2, [fill("same-id", DAY2, Side.BUY, 100, 10.0)],
                       {"600000.SH": 10.0})

    def test_missing_valuation_for_held_position_rolls_back(self):
        with self.assertRaisesRegex(ValueError, "缺少有效持仓估值"):
            self.apply(DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)], {})
        self.assertEqual(self.store.session_count("paper-main"), 0)

    def test_cash_only_sessions_and_empty_marks_are_supported(self):
        result = self.apply(DAY1, marks={})
        self.assertEqual(result.snapshot.positions, {})
        self.assertAlmostEqual(result.snapshot.total_asset, 100000.0)
        self.apply(DAY2, marks={})
        self.assertEqual(self.store.session_count("paper-main"), 2)

    def test_invalid_provenance_digest_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "64位小写SHA-256"):
            self.apply(DAY1, data_sha="not-a-digest")
        self.assertEqual(self.store.session_count("paper-main"), 0)

    def test_fill_must_belong_to_session_date(self):
        with self.assertRaisesRegex(ValueError, "执行日期必须"):
            self.apply(DAY1, [fill("buy-2", DAY2, Side.BUY, 100, 10.0)],
                       {"600000.SH": 10.0})

    def test_duplicate_account_creation_is_safe_but_cash_cannot_change(self):
        self.store.create_account("paper-main", 100000.0)
        with self.assertRaisesRegex(ValueError, "初始资金不一致"):
            self.store.create_account("paper-main", 200000.0)

    def test_accounts_are_isolated(self):
        self.store.create_account("paper-other", 50000.0)
        self.apply(DAY1, marks={})
        self.assertIsNone(self.store.latest_snapshot("paper-other"))
        other = self.store.apply_session(
            "paper-other", DAY1, (), {}, data_source="test-bars",
            data_sha256=DATA_SHA, calendar_source="test-calendar",
            calendar_sha256=CAL_SHA,
        )
        self.assertAlmostEqual(other.snapshot.total_asset, 50000.0)
        self.assertEqual(self.store.session_count("paper-main"), 1)

    def test_trade_ids_are_scoped_to_account(self):
        self.store.create_account("paper-other", 50000.0)
        self.apply(DAY1, [fill("shared-id", DAY1, Side.BUY, 100, 10.0)],
                   {"600000.SH": 10.0})
        other = self.store.apply_session(
            "paper-other", DAY1,
            [fill("shared-id", DAY1, Side.BUY, 100, 10.0)],
            {"600000.SH": 10.0}, data_source="test-bars",
            data_sha256=DATA_SHA, calendar_source="test-calendar",
            calendar_sha256=CAL_SHA,
        )
        self.assertEqual(other.snapshot.positions, {"600000.SH": 100})

    def test_latest_snapshot_survives_reopen(self):
        self.apply(DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)],
                   {"600000.SH": 10.5})
        reopened = SQLitePaperAccount(self.path)
        day, snapshot = reopened.latest_snapshot("paper-main")
        self.assertEqual(day, DAY1)
        self.assertEqual(snapshot.positions, {"600000.SH": 100})
        self.assertAlmostEqual(snapshot.total_asset, 100045.0)


    def test_export_package_contains_only_persisted_sessions_and_valid_digest(self):
        import hashlib
        import json

        self.apply(DAY1, [fill("buy-1", DAY1, Side.BUY, 100, 10.0)],
                   {"600000.SH": 10.0})
        package = self.store.export_package("paper-main")
        self.assertEqual(package["schema_version"], 1)
        self.assertEqual(package["environment"], "PAPER")
        self.assertEqual(package["account"]["account_id"], "paper-main")
        self.assertEqual(len(package["sessions"]), 1)
        self.assertEqual(package["sessions"][0]["positions"],
                         [{"code": "600000.SH", "quantity": 100}])
        self.assertEqual(package["sessions"][0]["data_source"], "test-bars")
        self.assertEqual(package["sessions"][0]["calendar_source"], "test-calendar")
        unsigned = {key: package[key] for key in
                    ("schema_version", "environment", "account", "sessions")}
        encoded = json.dumps(
            unsigned, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
        self.assertEqual(package["payload_sha256"], hashlib.sha256(encoded).hexdigest())
        self.assertRegex(package["batch_id"], r"^[A-Za-z0-9_-]{8,80}$")
        self.assertEqual(self.store.export_package("paper-main")["batch_id"],
                         package["batch_id"])

    def test_export_refuses_account_without_a_persisted_snapshot(self):
        with self.assertRaisesRegex(ValueError, "尚无已持久化"):
            self.store.export_package("paper-main")

    def test_export_refuses_legacy_placeholder_provenance(self):
        self.store.apply_session(
            "paper-main", DAY1, (), {},
            data_source="SIMULATED/PAPER", data_sha256="a" * 64,
            calendar_source="phase1-calendar", calendar_sha256="b" * 64,
        )
        with self.assertRaisesRegex(RuntimeError, "旧版PAPER快照缺少可验证"):
            self.store.export_package("paper-main")

    def test_export_limits_sessions_to_worker_import_window(self):
        for offset in range(95):
            day = date(2026, 1, 5) + timedelta(days=offset)
            if offset == 0:
                self.apply(day, marks={})
            else:
                # The store accepts monotonically increasing dates; weekends are
                # irrelevant to this storage-level boundary test.
                self.store.apply_session(
                    "paper-main", day, (), {}, data_source="test-bars",
                    data_sha256=DATA_SHA, calendar_source="test-calendar",
                    calendar_sha256=CAL_SHA,
                )
        package = self.store.export_package("paper-main")
        self.assertEqual(len(package["sessions"]), 90)
        self.assertEqual(package["sessions"][0]["session_date"],
                         (date(2026, 1, 5) + timedelta(days=5)).isoformat())


if __name__ == "__main__":
    unittest.main()

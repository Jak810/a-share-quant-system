import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from qiyun.paper_engine import PaperEngine

TZ = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "config" / "risk.paper.json"


class PaperEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = PaperEngine(self.tmp.name, policy_path=POLICY)

    def tearDown(self):
        self.tmp.cleanup()

    def test_steps_persist_quotes_orders_and_survive_restart(self):
        now = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        first = None
        for index in range(6):
            first = self.engine.step(now + timedelta(minutes=index))
        self.assertEqual(first["label"], "SIMULATED/PAPER")
        self.assertFalse(first["live_permission"])
        self.assertTrue(first["quotes"])
        self.assertTrue(first["orders"])
        self.assertEqual(len(first["strategies"]), 8)
        restarted = PaperEngine(self.tmp.name, policy_path=POLICY)
        snap = restarted.snapshot()
        self.assertEqual(snap["cash"], first["cash"])
        self.assertEqual(snap["positions"], first["positions"])
        self.assertGreaterEqual(snap["step"], 6)
        restarted_exits = restarted.snapshot()["exits"]
        self.assertEqual(restarted_exits, first["exits"])

    def test_duplicate_and_late_fills_do_not_double_count(self):
        now = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        self.engine.step(now)
        order = self.engine.snapshot()["orders"][0]
        fill_id = "fill-" + order["order_id"]
        before = self.engine.snapshot()["cash"]
        self.assertFalse(self.engine.apply_fill(fill_id, order["order_id"], 100, order["price"], late=True))
        self.assertEqual(self.engine.snapshot()["cash"], before)

    def test_disconnect_marks_stale_and_reconnect_resumes(self):
        now = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        self.engine.set_feed(False)
        stale = self.engine.step(now)
        self.assertEqual(stale["freshness"], "stale")
        self.engine.set_feed(True)
        fresh = self.engine.step(now + timedelta(minutes=1))
        self.assertEqual(fresh["freshness"], "fresh")
        self.assertGreater(fresh["step"], stale["step"])

    def test_reconciliation_mismatch_creates_alert(self):
        self.engine.step(datetime(2026, 12, 31, 10, 0, tzinfo=TZ))
        report = self.engine.reconcile(1.0, {"600000": 999})
        self.assertFalse(report["matched"])
        messages = [row["message"] for row in self.engine.snapshot()["alerts"]]
        self.assertTrue(any("reconciliation mismatch" in message for message in messages))

    def test_partial_fill_and_cancel_are_recorded(self):
        now = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        snap = None
        for index in range(12):
            snap = self.engine.step(now + timedelta(minutes=index))
        statuses = {row["status"] for row in snap["orders"]}
        self.assertTrue(statuses & {"PARTIAL", "CANCELLED", "FILLED"})
        self.assertTrue(any(row["status"] == "CANCELLED" for row in snap["orders"]) or any(row["status"] == "PARTIAL" for row in snap["orders"]))
        self.assertTrue(snap["exits"])
        self.assertEqual(len(snap["strategies"]), 8)
        self.assertTrue(any(row["family"] == "market_microstructure" and "blocked" in row["status"] for row in snap["strategies"]))
        later = None
        for index in range(12, 20):
            later = self.engine.step(now + timedelta(minutes=index))
        self.assertTrue(any(row["side"] == "sell" and row["status"] in {"FILLED", "PARTIAL", "CANCELLED"} for row in later["orders"]) or later["cash"] > snap["cash"])
        terminal = snap["terminal"]
        self.assertEqual(terminal["live_permission"], False)
        self.assertGreater(len(terminal["bars"]["600000"]["1m"]), 5)
        self.assertGreater(len(terminal["bars"]["600000"]["5m"]), 1)
        self.assertGreater(len(terminal["bars"]["600000"]["1D"]), 5)
        self.assertIn("net_liquidation", terminal["account"])
        self.assertIn("daily_pnl", terminal["account"])
        self.assertTrue(terminal["limit_utilisation"])
        self.assertTrue(any(row["stage"] == "RISK_CHECK" for events in terminal["order_timelines"].values() for row in events))
        if terminal["positions"]:
            self.assertIn("sellable", terminal["positions"][0])
            self.assertIn("avg_cost", terminal["positions"][0])

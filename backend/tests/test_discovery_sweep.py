import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from qiyun.global_research import AlgorithmDiscovery, GlobalAlgorithmDiscoveryInbox
from qiyun.discovery_sweep import PersistentDiscoverySweep

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
H = "a" * 64

def item(title, uri):
    return AlgorithmDiscovery(title, "momentum", uri, "PAPER", "UNKNOWN", NOW, H, "crossref")

class FakePagedConnector:
    def __init__(self): self.calls = []
    def search_page(self, query, *, limit, cursor, discovered_by):
        self.calls.append(cursor)
        if cursor is None: return (item("Paper one", "https://example.org/one"),), "page-2"
        if cursor == "page-2": return (item("Paper two", "https://example.org/two"),), None
        raise AssertionError("unexpected cursor")

class FailingOnceConnector(FakePagedConnector):
    def __init__(self):
        super().__init__()
        self.fail = True
    def search_page(self, query, *, limit, cursor, discovered_by):
        if self.fail:
            self.fail = False
            raise ConnectionError("temporary network failure")
        return super().search_page(query, limit=limit, cursor=cursor, discovered_by=discovered_by)

class PersistentDiscoverySweepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.sweep = PersistentDiscoverySweep(root / "sweep.sqlite3")
        self.inbox = GlobalAlgorithmDiscoveryInbox(root / "inbox.sqlite3")
    def tearDown(self): self.tmp.cleanup()

    def test_pagination_checkpoint_survives_restart(self):
        connector = FakePagedConnector()
        first = self.sweep.sweep(source="crossref", query="momentum", connector=connector,
            inbox=self.inbox, limit=1, max_pages=1, now=NOW)
        self.assertFalse(first.complete)
        self.assertEqual(first.next_cursor, "page-2")
        restarted = PersistentDiscoverySweep(Path(self.tmp.name) / "sweep.sqlite3")
        second = restarted.sweep(source="crossref", query="momentum", connector=connector,
            inbox=self.inbox, limit=1, max_pages=2, now=NOW)
        self.assertTrue(second.complete)
        self.assertEqual(connector.calls, [None, "page-2"])
        self.assertEqual(len(self.inbox.list()), 2)

    def test_transient_failure_retries_without_advancing_cursor(self):
        connector = FailingOnceConnector()
        delays = []
        result = self.sweep.sweep(source="crossref", query="momentum", connector=connector,
            inbox=self.inbox, retries=2, backoff_seconds=0.1, sleep=delays.append, now=NOW)
        self.assertTrue(result.complete)
        self.assertEqual(delays, [0.1])
        self.assertEqual(len(self.inbox.list()), 2)

    def test_permanent_failure_does_not_advance_checkpoint(self):
        class Broken:
            def search_page(self, *args, **kwargs):
                raise ValueError("malformed metadata")
        with self.assertRaises(ValueError):
            self.sweep.sweep(source="broken", query="x", connector=Broken(), inbox=self.inbox, now=NOW)
        with self.sweep._db() as db:
            row = db.execute("SELECT cursor,completed,pages_total FROM discovery_sweep_state WHERE source='broken'").fetchone()
        self.assertEqual(row, (None, 0, 0))

    def test_durable_interval_schedule_runs_only_when_due(self):
        connector = FakePagedConnector()
        self.sweep.schedule(source="crossref", query="momentum", interval_seconds=3600, first_run_at=NOW)
        early = self.sweep.run_due(connectors={"crossref": connector}, inbox=self.inbox,
            now=datetime(2027, 1, 1, 11, 59, tzinfo=timezone.utc))
        self.assertEqual(early, ())
        due = self.sweep.run_due(connectors={"crossref": connector}, inbox=self.inbox,
            now=NOW, limit=1, max_pages=2)
        self.assertEqual(len(due), 1)
        self.assertTrue(due[0].complete)
        self.assertEqual(len(self.inbox.list()), 2)

if __name__ == "__main__":
    unittest.main()

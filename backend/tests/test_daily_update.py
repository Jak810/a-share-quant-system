import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from qiyun.data_ingest import OHLCVBar
from qiyun.daily_update import UpdateRunStore, run_daily_update
from qiyun.market_store import BarRequest, SQLiteMarketStore

TZ = timezone(timedelta(hours=8))
DAY = datetime(2026, 1, 5, 15, tzinfo=TZ)

class Provider:
    def __init__(self, provider_id, bars=None, error=None):
        self.provider_id, self.bars, self.error = provider_id, bars or [], error
        self.calls = 0
    def fetch_bars(self, request):
        self.calls += 1
        if self.error: raise self.error
        return self.bars

def make_bar(source="p"):
    return OHLCVBar("000001.SZ", DAY, 10, 10.5, 9.8, 10.2, 100000, 1020000,
                    source, "raw", False, False, False)

class DailyUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.market = SQLiteMarketStore(root / "market.db")
        self.runs = UpdateRunStore(root / "runs.db")
        self.request = BarRequest(("000001.SZ",), date(2026,1,5), date(2026,1,5))
        self.now = lambda: datetime(2026,1,5,16,tzinfo=TZ)
    def tearDown(self): self.tmp.cleanup()
    def run_task(self, providers, **kwargs):
        return run_daily_update(providers=providers, request=self.request, market_store=self.market,
            run_store=self.runs, expected_sessions=["2026-01-05"], now=self.now, **kwargs)
    def test_success_and_idempotent_repeat(self):
        p = Provider("p", [make_bar()])
        a = self.run_task([p]); b = self.run_task([p])
        self.assertEqual(a.status, "success")
        self.assertTrue(a.coverage_complete)
        self.assertEqual(a.inserted_bars, 1)
        self.assertEqual(a, b)
        self.assertEqual(p.calls, 1)
    def test_missing_session_fails_closed(self):
        report = self.run_task([Provider("p", [])], max_attempts=1)
        self.assertEqual(report.status, "failed")
    def test_incomplete_coverage_recorded(self):
        report = run_daily_update(providers=[Provider("p", [make_bar()])], request=self.request,
            market_store=self.market, run_store=self.runs, expected_sessions=["2026-01-05", "2026-01-06"],
            now=self.now, max_attempts=1)
        self.assertEqual(report.status, "failed")
        self.assertFalse(report.coverage_complete)
        self.assertIn("覆盖审计失败", report.error)
    def test_provider_fetch_retries(self):
        p = Provider("p", error=TimeoutError("offline"))
        report = self.run_task([p], max_attempts=3)
        self.assertEqual(report.attempts, 3)
        self.assertEqual(p.calls, 3)
    def test_bad_contract_not_retried(self):
        p = Provider("p", [make_bar("other")])
        report = self.run_task([p], max_attempts=4)
        self.assertEqual(report.attempts, 1)
        self.assertIn("来源与供应商", report.error)
    def test_running_duplicate_is_rejected(self):
        self.runs.start("2026-01-05:2026-01-05:2026-01-05:raw:", "manual")
        with self.assertRaisesRegex(RuntimeError, "仍在运行"):
            self.run_task([Provider("p", [make_bar()])])
    def test_failed_run_is_not_silently_retried(self):
        self.run_task([Provider("p", error=TimeoutError())], max_attempts=1)
        with self.assertRaisesRegex(RuntimeError, "已有失败记录"):
            self.run_task([Provider("p", [make_bar()])])
    def test_explicit_run_label_allows_a_separately_audited_retry(self):
        first = self.run_task([Provider("p", error=TimeoutError())], max_attempts=1)
        second = self.run_task([Provider("p", [make_bar()])], max_attempts=1, run_label="manual-retry-1")
        self.assertEqual(first.status, "failed")
        self.assertEqual(second.status, "success")
        self.assertNotEqual(first.run_key, second.run_key)
    def test_requires_trusted_calendar(self):
        with self.assertRaisesRegex(ValueError, "可信交易日历"):
            run_daily_update(providers=[Provider("p", [make_bar()])], request=self.request,
                market_store=self.market, run_store=self.runs, expected_sessions=[], now=self.now)

if __name__ == "__main__": unittest.main()

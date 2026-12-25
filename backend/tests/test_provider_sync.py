import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from qiyun.data_ingest import OHLCVBar
from qiyun.market_store import BarRequest, ProviderTransportError, SQLiteMarketStore
from qiyun.provider_sync import sync_with_failover

TZ = timezone(timedelta(hours=8))
DAY = datetime(2026, 1, 5, 15, tzinfo=TZ)

class Provider:
    def __init__(self, provider_id, result=None, error=None):
        self.provider_id, self.result, self.error = provider_id, result, error
    def fetch_bars(self, request):
        if self.error: raise self.error
        return self.result

def bar(source="primary", close=10.2):
    return OHLCVBar("000001.SZ", DAY, 10, 10.5, 9.8, close, 100000, 1020000,
                    source, "raw", False, False, False)

class ProviderFailoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SQLiteMarketStore(Path(self.tmp.name) / "market.db")
        self.request = BarRequest(("000001.SZ",), date(2026,1,1), date(2026,1,31))
    def tearDown(self): self.tmp.cleanup()

    def test_fallback_after_transport_error(self):
        result = sync_with_failover([
            Provider("primary", error=TimeoutError("timeout")),
            Provider("backup", [bar("backup")])], self.request, self.store)
        self.assertTrue(result.used_fallback)
        self.assertEqual([a.status for a in result.attempts], ["fetch_failed", "success"])
        self.assertEqual(result.sync.provider, "backup")

    def test_fallback_after_empty_response(self):
        result = sync_with_failover([Provider("primary", []), Provider("backup", [bar("backup")])],
                                   self.request, self.store)
        self.assertTrue(result.used_fallback)
        self.assertEqual(result.attempts[0].status, "empty")

    def test_contract_error_does_not_fallback(self):
        with self.assertRaisesRegex(ValueError, "来源与供应商"):
            sync_with_failover([Provider("primary", [bar("wrong")]),
                                Provider("backup", [bar("backup")])], self.request, self.store)
        self.assertEqual(self.store.load_bars(["000001.SZ"], date(2026,1,1), date(2026,1,31)), ())

    def test_store_conflict_does_not_fallback(self):
        sync_with_failover([Provider("primary", [bar()])], self.request, self.store)
        with self.assertRaisesRegex(ValueError, "行情冲突"):
            sync_with_failover([Provider("primary", [bar(close=10.3)]),
                                Provider("backup", [bar("backup")])], self.request, self.store)

    def test_all_failures_report_attempts_and_write_nothing(self):
        with self.assertRaisesRegex(RuntimeError, "所有行情供应商均获取失败"):
            sync_with_failover([Provider("p1", error=TimeoutError()), Provider("p2", [])],
                               self.request, self.store)
        self.assertEqual(self.store.load_bars(["000001.SZ"], date(2026,1,1), date(2026,1,31)), ())

    def test_duplicate_provider_ids_rejected(self):
        with self.assertRaisesRegex(ValueError, "不能重复"):
            sync_with_failover([Provider("same", []), Provider("same", [])], self.request, self.store)

    def test_empty_provider_list_rejected(self):
        with self.assertRaisesRegex(ValueError, "至少需要"):
            sync_with_failover([], self.request, self.store)

    def test_transport_error_details_are_redacted(self):
        with self.assertRaises(RuntimeError) as caught:
            sync_with_failover(
                [Provider("primary", error=ProviderTransportError("api_token=secret-value"))],
                self.request, self.store,
            )
        self.assertNotIn("secret-value", str(caught.exception))
        self.assertIn("ProviderTransportError", str(caught.exception))

    def test_data_contract_exceptions_do_not_trigger_provider_failover(self):
        with self.assertRaisesRegex(ValueError,"malformed vendor payload"):
            sync_with_failover(
                [Provider("primary",error=ValueError("malformed vendor payload")),
                 Provider("backup",[bar("backup")])],
                self.request,self.store,
            )
        self.assertEqual(self.store.load_bars(["000001.SZ"],date(2026,1,1),date(2026,1,31)),())

    def test_explicit_transport_error_triggers_provider_failover(self):
        result=sync_with_failover(
            [Provider("primary",error=ProviderTransportError("temporary outage")),
             Provider("backup",[bar("backup")])],
            self.request,self.store,
        )
        self.assertTrue(result.used_fallback)
        self.assertEqual([attempt.status for attempt in result.attempts],["fetch_failed","success"])

    def test_partial_provider_contract_error_does_not_fallback(self):
        partial = Provider("primary", [bar()])
        backup = Provider("backup", [bar("backup")])
        request = BarRequest(("000001.SZ","000002.SZ"),date(2026,1,1),date(2026,1,31))
        with self.assertRaisesRegex(ValueError,"未覆盖全部请求证券"):
            sync_with_failover([partial,backup],request,self.store)
        self.assertEqual(self.store.load_bars(["000001.SZ","000002.SZ"],date(2026,1,1),date(2026,1,31)),())

if __name__ == "__main__": unittest.main()

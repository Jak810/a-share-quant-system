import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from qiyun.data_ingest import OHLCVBar
from qiyun.market_store import BarRequest, SQLiteMarketStore, sync_provider

TZ = timezone(timedelta(hours=8))
BAR = OHLCVBar("000001.SZ", datetime(2026,1,5,15,tzinfo=TZ), 10,10.5,9.8,10.2,
               100000,1020000,"demo_provider","raw",False,False,False)
class DemoProvider:
    provider_id = "demo_provider"
    def __init__(self, bars): self.bars = bars
    def fetch_bars(self, request): return self.bars

class MarketStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SQLiteMarketStore(Path(self.tmp.name)/"market.db")
        self.request = BarRequest(("000001.SZ",),date(2026,1,1),date(2026,1,31),"raw")
    def tearDown(self): self.tmp.cleanup()
    def test_sync_and_idempotency(self):
        p=DemoProvider([BAR]); first=sync_provider(p,self.request,self.store)
        second=sync_provider(p,self.request,self.store)
        self.assertEqual((first.inserted_bars,first.unchanged_bars),(1,0))
        self.assertEqual((second.inserted_bars,second.unchanged_bars),(0,1))
        loaded=self.store.load_bars(["000001.SZ"],date(2026,1,1),date(2026,1,31))
        self.assertEqual(loaded,(BAR,))
    def test_conflicting_rewrite_rejected(self):
        sync_provider(DemoProvider([BAR]),self.request,self.store)
        changed=OHLCVBar("000001.SZ",BAR.timestamp,10,10.5,9.8,10.3,100000,1030000,
                         "demo_provider","raw",False,False,False)
        with self.assertRaisesRegex(ValueError,"行情冲突"):
            sync_provider(DemoProvider([changed]),self.request,self.store)
    def test_multiple_sources_require_explicit_selection(self):
        sync_provider(DemoProvider([BAR]),self.request,self.store)
        class OtherProvider:
            provider_id = "other_provider"
            def fetch_bars(self, request):
                return [OHLCVBar("000001.SZ",BAR.timestamp,10,10.5,9.8,10.2,100000,1020000,
                                 "other_provider","raw",False,False,False)]
        sync_provider(OtherProvider(),self.request,self.store)
        with self.assertRaisesRegex(ValueError,"明确指定source"):
            self.store.load_bars(["000001.SZ"],date(2026,1,1),date(2026,1,31))
        chosen=self.store.load_bars(["000001.SZ"],date(2026,1,1),date(2026,1,31),source="demo_provider")
        self.assertEqual(len(chosen),1)
    def test_provider_mismatch_rejected(self):
        wrong=OHLCVBar("000001.SZ",BAR.timestamp,10,10.5,9.8,10.2,100000,1020000,
                       "other","raw",False,False,False)
        with self.assertRaisesRegex(ValueError,"来源与供应商"):
            sync_provider(DemoProvider([wrong]),self.request,self.store)
    def test_out_of_request_rejected(self):
        wrong=OHLCVBar("000002.SZ",BAR.timestamp,10,10.5,9.8,10.2,100000,1020000,
                       "demo_provider","raw",False,False,False)
        with self.assertRaisesRegex(ValueError,"请求范围"):
            sync_provider(DemoProvider([wrong]),self.request,self.store)
    def test_calendar_explicit_source(self):
        self.store.write_calendar("SSE",[(date(2026,1,5),True),(date(2026,1,6),False)],"calendar_x","a"*64)
        self.assertTrue(self.store.is_open_day("SSE",date(2026,1,5),"calendar_x"))
        self.assertIsNone(self.store.is_open_day("SSE",date(2026,1,5),"other"))
    def test_calendar_duplicate_date_rejected(self):
        with self.assertRaisesRegex(ValueError,"不能重复"):
            self.store.write_calendar("SSE",[(date(2026,1,5),True),(date(2026,1,5),False)],"x","a"*64)
    def test_calendar_rejects_nonhex_digest_and_non_date_rows(self):
        with self.assertRaisesRegex(ValueError,"批次哈希"):
            self.store.write_calendar("SSE",[(date(2026,1,5),True)],"calendar_x","g"*64)
        with self.assertRaisesRegex(ValueError,"必须为date"):
            self.store.write_calendar("SSE",[("2026-01-05",True)],"calendar_x","a"*64)

    def test_calendar_idempotent_and_conflict_protected(self):
        rows=[(date(2026,1,5),True)]
        self.assertEqual(self.store.write_calendar("SSE",rows,"calendar_x","a"*64),1)
        self.assertEqual(self.store.write_calendar("SSE",rows,"calendar_x","b"*64),0)
        with self.assertRaisesRegex(ValueError,"交易日历冲突"):
            self.store.write_calendar("SSE",[(date(2026,1,5),False)],"calendar_x","c"*64)
    def test_invalid_request_rejected(self):
        with self.assertRaises(ValueError): BarRequest(("000001.SZ","000001.SZ"),date(2026,1,1),date(2026,1,2))
        with self.assertRaisesRegex(ValueError,"规范化"):
            self.store.load_bars([" 000001.SZ"],date(2026,1,1),date(2026,1,31))
        with self.assertRaisesRegex(ValueError,"不得为字符串"):
            self.store.load_bars("000001.SZ",date(2026,1,1),date(2026,1,31))
    def test_empty_provider_rejected(self):
        with self.assertRaisesRegex(ValueError,"未返回"):
            sync_provider(DemoProvider([]),self.request,self.store)
    def test_load_bars_rejects_corrupt_persisted_market_flags(self):
        sync_provider(DemoProvider([BAR]),self.request,self.store)
        with self.store._connect() as con:
            con.execute(
                "UPDATE market_bars SET limit_up=2 WHERE code=?",
                ("000001.SZ",),
            )
        with self.assertRaisesRegex(ValueError,"无效停牌/涨跌停标志"):
            self.store.load_bars(["000001.SZ"],date(2026,1,1),date(2026,1,31))

    def test_partial_requested_code_coverage_rejected_without_writes(self):
        request=BarRequest(("000001.SZ","000002.SZ"),date(2026,1,1),date(2026,1,31),"raw")
        with self.assertRaisesRegex(ValueError,"未覆盖全部请求证券:000002.SZ"):
            sync_provider(DemoProvider([BAR]),request,self.store)
        self.assertEqual(self.store.load_bars(["000001.SZ","000002.SZ"],date(2026,1,1),date(2026,1,31)),())

    def test_duplicate_provider_bars_rejected_before_write(self):
        with self.assertRaisesRegex(ValueError,"重复证券与时间"):
            sync_provider(DemoProvider([BAR,BAR]),self.request,self.store)
        self.assertEqual(self.store.load_bars(["000001.SZ"],date(2026,1,1),date(2026,1,31)),())

    def test_request_rejects_noncanonical_code_and_datetime(self):
        with self.assertRaisesRegex(ValueError,"规范化"):
            BarRequest((" 000001.SZ",),date(2026,1,1),date(2026,1,31))
        with self.assertRaisesRegex(ValueError,"必须为date"):
            BarRequest(("000001.SZ",),datetime(2026,1,1,tzinfo=TZ),date(2026,1,31))

    def test_store_audit_binds_snapshot_and_expected_panel(self):
        sync_provider(DemoProvider([BAR]), self.request, self.store)
        result = self.store.audit_dataset(
            ("000001.SZ",), date(2026, 1, 1), date(2026, 1, 31),
            source="demo_provider", adjustment_basis="raw",
            expected_observations=(("000001.SZ", date(2026, 1, 5)),),
            source_lineage_verified=True,
            corporate_actions_point_in_time=True,
            trading_calendar_verified=True,
            future_available_at_count=0,
        )
        self.assertTrue(result.eligible)
        self.assertEqual(result.observation_count, 1)
        self.assertEqual(result.expected_observation_count, 1)
        self.assertEqual(len(result.dataset_sha256), 64)

if __name__ == "__main__": unittest.main()

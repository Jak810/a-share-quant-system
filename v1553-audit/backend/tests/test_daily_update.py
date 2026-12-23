import tempfile
import hashlib
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from qiyun.data_ingest import OHLCVBar, OHLCV_SCHEMA_SHA256
from qiyun.daily_update import (
    DailyUpdateReport, UpdateRunStore, build_daily_update_run_key,
    run_daily_update, sign_daily_update_snapshot,
)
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
    def test_run_key_binds_universe_and_provider_scope(self):
        first = build_daily_update_run_key(
            as_of=date(2026,1,5), request=self.request,
            providers=[Provider("primary"),Provider("backup")],
            expected_sessions=["2026-01-05"], market_store=self.market,
        )
        reversed_priority = build_daily_update_run_key(
            as_of=date(2026,1,5), request=self.request,
            providers=[Provider("backup"),Provider("primary")],
            expected_sessions=["2026-01-05"], market_store=self.market,
        )
        extended = BarRequest(("000001.SZ","000002.SZ"),date(2026,1,5),date(2026,1,5))
        different_universe = build_daily_update_run_key(
            as_of=date(2026,1,5), request=extended,
            providers=[Provider("primary"),Provider("backup")],
            expected_sessions=["2026-01-05"], market_store=self.market,
        )
        calendar_request = BarRequest(("000001.SZ","000002.SZ"),date(2026,1,5),date(2026,1,6))
        different_calendar = build_daily_update_run_key(
            as_of=date(2026,1,5), request=calendar_request,
            providers=[Provider("primary"),Provider("backup")],
            expected_sessions=["2026-01-05","2026-01-06"], market_store=self.market,
        )
        different_label = build_daily_update_run_key(
            as_of=date(2026,1,5), request=self.request,
            providers=[Provider("primary"),Provider("backup")],
            expected_sessions=["2026-01-05"], market_store=self.market,
            run_label="manual-retry",
        )
        self.assertNotEqual(first,reversed_priority)
        self.assertNotEqual(first,different_universe)
        self.assertNotEqual(first,different_calendar)
        self.assertNotEqual(first,different_label)

    def test_successful_daily_update_can_be_signed_as_dataset_provenance(self):
        report = self.run_task([Provider("akshare",[make_bar("akshare")])])
        signer = lambda key_id, payload: hashlib.sha256(key_id.encode()+payload).hexdigest()
        manifest = sign_daily_update_snapshot(
            report, run_store=self.runs, dataset_id="a-share-daily-bars",
            signer_key_id="market-data-signer-v1", signer=signer,
        )
        self.assertEqual(manifest.dataset_sha256,report.batch_sha256)
        self.assertEqual(manifest.schema_sha256,OHLCV_SCHEMA_SHA256)
        self.assertEqual(manifest.snapshot_id,report.run_id)
        self.assertEqual(manifest.available_through,datetime.fromisoformat(report.available_through))
        self.assertEqual(manifest.retrieved_at,datetime.fromisoformat(report.retrieved_at))
        self.assertTrue(manifest.verify(
            lambda key_id,payload,signature:
                signature == hashlib.sha256(key_id.encode()+payload).hexdigest(),
            expected_dataset_sha256=report.batch_sha256,as_of=self.now(),
            allowed_providers=frozenset({"akshare"}),
        ))

    def test_forged_daily_update_report_cannot_be_signed(self):
        report = self.run_task([Provider("akshare",[make_bar("akshare")])])
        forged = DailyUpdateReport(
            report.run_id,report.run_key,"success",report.attempts,
            report.provider,report.inserted_bars,report.unchanged_bars,
            False,None,report.batch_sha256,report.available_through,report.retrieved_at,
        )
        with self.assertRaisesRegex(PermissionError,"与持久化任务记录不一致"):
            sign_daily_update_snapshot(
                forged,run_store=self.runs,dataset_id="a-share-daily-bars",
                signer_key_id="market-data-signer-v1",
                signer=lambda key,payload:"signature",
            )

    def test_failed_daily_update_cannot_be_signed_as_dataset_provenance(self):
        failed = self.run_task([Provider("akshare",error=TimeoutError("offline"))],max_attempts=1)
        with self.assertRaisesRegex(PermissionError,"覆盖完整且持久化成功"):
            sign_daily_update_snapshot(
                failed,run_store=self.runs,dataset_id="a-share-daily-bars",
                signer_key_id="market-data-signer-v1",
                signer=lambda key,payload:"signature",
            )

    def test_success_for_one_universe_does_not_skip_another_universe(self):
        first = self.run_task([Provider("p",[make_bar()])])
        extended = BarRequest(("000001.SZ","000002.SZ"),date(2026,1,5),date(2026,1,5))
        second = run_daily_update(
            providers=[Provider("p",[make_bar()])], request=extended,
            market_store=self.market, run_store=self.runs,
            expected_sessions=["2026-01-05"], now=self.now, max_attempts=1,
        )
        self.assertEqual(first.status,"success")
        self.assertEqual(second.status,"failed")
        self.assertNotEqual(first.run_key,second.run_key)

    def test_success_and_idempotent_repeat(self):
        p = Provider("p", [make_bar()])
        a = self.run_task([p]); b = self.run_task([p])
        self.assertEqual(a.status, "success")
        self.assertTrue(a.coverage_complete)
        self.assertEqual(a.inserted_bars, 1)
        self.assertEqual(len(a.batch_sha256),64)
        self.assertIsNotNone(a.available_through)
        self.assertIsNotNone(a.retrieved_at)
        self.assertEqual(a.batch_sha256,b.batch_sha256)
        self.assertEqual(a, b)
        self.assertEqual(p.calls, 1)
    def test_missing_session_fails_closed(self):
        report = self.run_task([Provider("p", [])], max_attempts=1)
        self.assertEqual(report.status, "failed")
    def test_incomplete_coverage_recorded(self):
        extended = BarRequest(("000001.SZ",), date(2026,1,5), date(2026,1,6))
        report = run_daily_update(providers=[Provider("p", [make_bar()])], request=extended,
            market_store=self.market, run_store=self.runs, expected_sessions=["2026-01-05", "2026-01-06"],
            now=self.now, max_attempts=1)
        self.assertEqual(report.status, "failed")
        self.assertFalse(report.coverage_complete)
        self.assertEqual(len(report.batch_sha256),64)
        self.assertIn("覆盖审计失败", report.error)
    def test_unclassified_provider_error_message_is_redacted(self):
        report = self.run_task(
            [Provider("p", error=RuntimeError("api_secret=do-not-persist"))],
            max_attempts=1,
        )
        self.assertEqual(report.status,"failed")
        self.assertEqual(report.error,"RuntimeError")
        self.assertNotIn("do-not-persist",report.error)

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
    def test_stale_update_recovery_requires_literal_process_death_confirmation(self):
        started = self.now() - timedelta(minutes=20)
        run_key = "stale-run-key"
        self.runs.start(run_key,"stale-run-id",started_at=started)
        self.assertFalse(self.runs.recover_stale(
            run_key,now=self.now(),minimum_age=timedelta(minutes=5),
            is_running=lambda _: True,
        ))
        self.assertFalse(self.runs.recover_stale(
            run_key,now=self.now(),minimum_age=timedelta(minutes=5),
            is_running=lambda _: 0,
        ))
        self.assertEqual(self.runs.get(run_key).status,"running")
        self.assertTrue(self.runs.recover_stale(
            run_key,now=self.now(),minimum_age=timedelta(minutes=5),
            is_running=lambda _: False,
        ))
        recovered = self.runs.get(run_key)
        self.assertEqual(recovered.status,"failed")
        self.assertEqual(recovered.error,"ProcessLost: stale update process confirmed not running")
        self.assertFalse(self.runs.recover_stale(
            run_key,now=self.now(),minimum_age=timedelta(minutes=5),
            is_running=lambda _: False,
        ))

    def test_late_worker_cannot_overwrite_recovered_failed_run(self):
        started = self.now() - timedelta(minutes=20)
        run_key = "late-worker-run"
        self.runs.start(run_key,"late-worker-id",started_at=started)
        self.assertTrue(self.runs.recover_stale(
            run_key,now=self.now(),minimum_age=timedelta(minutes=5),
            is_running=lambda _: False,
        ))
        late_success = DailyUpdateReport(
            "late-worker-id",run_key,"success",1,"p",1,0,True,None,
        )
        with self.assertRaisesRegex(RuntimeError,"租约已失效"):
            self.runs.finish(late_success)
        self.assertEqual(self.runs.get(run_key).status,"failed")

    def test_running_duplicate_is_rejected(self):
        run_key = build_daily_update_run_key(
            as_of=date(2026,1,5), request=self.request,
            providers=[Provider("p", [make_bar()])],
            expected_sessions=["2026-01-05"], market_store=self.market,
        )
        self.runs.start(run_key, "manual")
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

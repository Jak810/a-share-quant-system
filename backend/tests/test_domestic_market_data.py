import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.akshare_provider import (
    AkShareCalendarProvider, AkShareEtfDailyProvider, AkShareSecurityNameProvider,
)
from qiyun.data_ingest import DataBatch, OHLCVBar
from qiyun.dataset_provenance import SignedDatasetManifest
from qiyun.candidate_grade_universe import security_master_snapshot_sha256
from qiyun.full_market_screen import FullMarketScreenConfig, screen_full_market
from qiyun.licensed_market_vendor import LicensedMarketVendor, licensed_vendor_status
from qiyun.market_store import BarRequest, SQLiteMarketStore
from qiyun.quality_monitor import monitor_market_quality
from qiyun.trading_calendar import (
    calendar_coverage_complete, calendar_rows_from_open_dates, ingest_trading_calendar,
    open_sessions,
)
from qiyun.universe import ScanConfig, SecurityAttributePeriod, SecurityMasterRecord, scan_universe

TZ = timezone(timedelta(hours=8))


class FakeFrame:
    def __init__(self, rows):
        self.rows = rows

    def iterrows(self):
        return iter(enumerate(self.rows))


class FakeAkShare:
    def tool_trade_date_hist_sina(self):
        return FakeFrame([{"trade_date": "2026-01-05"}, {"trade_date": "2026-01-06"}])

    def fund_etf_hist_em(self, **kwargs):
        self.kwargs = kwargs
        return FakeFrame([{
            "日期": "2026-01-05", "开盘": 1.0, "最高": 1.1, "最低": 0.9,
            "收盘": 1.05, "成交量": 10, "成交额": 1000,
        }])

    def stock_info_a_code_name(self):
        return FakeFrame([{"code": "600000", "name": "浦发银行"}])


def flags(code, day):
    return {"suspended": False, "limit_up": False, "limit_down": False}


def bar(code, day, amount=50_000_000):
    stamp = datetime(day.year, day.month, day.day, 15, tzinfo=TZ)
    return OHLCVBar(code, stamp, 10, 10.2, 9.8, 10, 1_000_000, amount, "fixture", "raw", False, False, False)


class DomesticMarketDataTests(unittest.TestCase):
    def test_licensed_vendor_fails_closed(self):
        status = licensed_vendor_status("wind")
        self.assertEqual(status.availability, "blocked_license")
        vendor = LicensedMarketVendor("choice")
        with self.assertRaises(PermissionError):
            vendor.fetch_bars(BarRequest(("600000",), date(2026, 1, 5), date(2026, 1, 5)))
        with self.assertRaises(PermissionError):
            vendor.fetch_calendar("SSE", date(2026, 1, 5), date(2026, 1, 6))

    def test_calendar_rejects_empty_open_list_and_does_not_infer_weekdays(self):
        with self.assertRaises(ValueError):
            calendar_rows_from_open_dates(date(2026, 1, 5), date(2026, 1, 6), ())
        rows = calendar_rows_from_open_dates(date(2026, 1, 5), date(2026, 1, 7), (date(2026, 1, 5),))
        self.assertEqual(rows, (
            (date(2026, 1, 5), True),
            (date(2026, 1, 6), False),
            (date(2026, 1, 7), False),
        ))

    def test_akshare_calendar_and_etf_and_names(self):
        fake = FakeAkShare()
        opens = AkShareCalendarProvider(fake).fetch_open_dates(date(2026, 1, 5), date(2026, 1, 6))
        self.assertEqual(opens, (date(2026, 1, 5), date(2026, 1, 6)))
        etf = AkShareEtfDailyProvider(fake, flags)
        bars = etf.fetch_bars(BarRequest(("510300",), date(2026, 1, 5), date(2026, 1, 5), "raw"))
        self.assertEqual(bars[0].volume, 1000)
        self.assertEqual(bars[0].source, "akshare_fund_etf_hist_em")
        with self.assertRaises(ValueError):
            AkShareSecurityNameProvider(fake, None)
        names = AkShareSecurityNameProvider(fake, lambda code, name: {}).fetch_names()
        self.assertEqual(names, (("600000", "浦发银行"),))

    def test_quality_monitor_requires_stored_calendar(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMarketStore(Path(tmp) / "m.sqlite")
            master = SecurityMasterRecord(
                "600000", "浦发", "SSE", "MAIN", "银行", date(1999, 11, 10),
            )
            bars = (bar("600000", date(2026, 1, 5)),)
            missing = monitor_market_quality(
                store, bars, (master,), exchange="SSE", calendar_source="fixture_cal",
                start=date(2026, 1, 5), end=date(2026, 1, 5),
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                monitored_at=datetime(2026, 1, 5, 16, tzinfo=TZ),
            )
            self.assertFalse(missing.calendar_complete)
            self.assertFalse(missing.evidence.trading_calendar_verified)
            self.assertIn("TRADING_CALENDAR_UNVERIFIED", missing.evidence.blockers)

            ingest_trading_calendar(
                store, exchange="SSE", start=date(2026, 1, 5), end=date(2026, 1, 5),
                open_dates=(date(2026, 1, 5),), source="fixture_cal",
            )
            self.assertTrue(calendar_coverage_complete(
                store, "SSE", "fixture_cal", date(2026, 1, 5), date(2026, 1, 5),
            ))
            self.assertEqual(
                open_sessions(store, "SSE", "fixture_cal", date(2026, 1, 5), date(2026, 1, 5)),
                (date(2026, 1, 5),),
            )
            ok = monitor_market_quality(
                store, bars, (master,), exchange="SSE", calendar_source="fixture_cal",
                start=date(2026, 1, 5), end=date(2026, 1, 5),
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                monitored_at=datetime(2026, 1, 5, 16, tzinfo=TZ),
            )
            self.assertTrue(ok.evidence.trading_calendar_verified)
            self.assertTrue(ok.evidence.eligible)

    def test_official_calendar_cannot_be_claimed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteMarketStore(Path(tmp) / "m.sqlite")
            with self.assertRaises(PermissionError):
                ingest_trading_calendar(
                    store, exchange="SSE", start=date(2026, 1, 5), end=date(2026, 1, 5),
                    open_dates=(date(2026, 1, 5),), source="sse", official=True,
                )


class ScreeningFilterTests(unittest.TestCase):
    def _batch(self, code="000001.SZ", n=25):
        bars = []
        start = datetime(2026, 1, 1, 15, tzinfo=TZ)
        for i in range(n):
            close = 10 * (1 + 0.002 * i)
            bars.append(OHLCVBar(
                code, start + timedelta(days=i), close, close * 1.01, close * 0.99, close,
                1_000_000, 50_000_000, "fixture", "raw", False, False, False,
            ))
        return DataBatch(tuple(bars), "fixture", "b" * 64, len(bars), "raw")

    def test_listing_age_and_board_filters(self):
        batch = self._batch()
        young = SecurityMasterRecord(
            "000001.SZ", "新股", "SZSE", "MAIN", "软件", date(2026, 1, 20),
        )
        report = scan_universe(
            batch, [young],
            ScanConfig(min_average_amount=1, min_listing_calendar_days=60),
        )
        self.assertEqual(report.excluded["listing_age"], 1)
        star = SecurityMasterRecord(
            "000001.SZ", "样例", "SZSE", "STAR", "软件", date(2020, 1, 1),
        )
        blocked = scan_universe(
            batch, [star],
            ScanConfig(min_average_amount=1, allowed_boards=("MAIN",)),
        )
        self.assertEqual(blocked.excluded["board"], 1)
        unknown = SecurityMasterRecord(
            "000001.SZ", "样例", "SZSE", "UNKNOWN", "软件", date(2020, 1, 1),
        )
        rules = scan_universe(
            batch, [unknown],
            ScanConfig(min_average_amount=1, require_board_rules=True),
        )
        self.assertEqual(rules.excluded["board_rules"], 1)

    def test_full_market_requires_three_exchanges_etf_and_pit(self):
        as_of = datetime(2026, 1, 25, 16, tzinfo=TZ)
        masters = []
        bars = []
        attrs = []
        specs = (
            ("600000", "SSE", "MAIN", False),
            ("000001", "SZSE", "MAIN", False),
            ("830000", "BSE", "BSE", False),
            ("510300", "SSE", "ETF", True),
        )
        start = datetime(2026, 1, 1, 15, tzinfo=TZ)
        for code, exchange, board, is_etf in specs:
            masters.append(SecurityMasterRecord(
                code, code, exchange, board, "综合", date(2018, 1, 1), is_etf=is_etf,
            ))
            attrs.append(SecurityAttributePeriod(
                code, date(2018, 1, 1), None, board, "综合", False, is_etf,
                "fixture", "c" * 64,
            ))
            for i in range(25):
                close = 10 + i * 0.01
                bars.append(OHLCVBar(
                    code, start + timedelta(days=i), close, close, close, close,
                    1_000_000, 50_000_000, "fixture", "raw", False, False, False,
                ))
        batch = DataBatch(tuple(bars), "fixture", "d" * 64, len(bars), "raw")

        def signed_snapshot(master_rows, attribute_rows):
            digest = security_master_snapshot_sha256(master_rows, attribute_rows)
            return {
                "security_master_manifest": SignedDatasetManifest(
                    provider_id="fixture", dataset_id="cn-ashare-security-master-v1",
                    snapshot_id="snapshot-" + digest[:12], dataset_sha256=digest,
                    schema_sha256="e" * 64, retrieved_at=as_of + timedelta(seconds=1),
                    available_through=as_of, signer_key_id="fixture-key",
                    signature="fixture-signature",
                ),
                "security_master_verifier": lambda key, payload, signature:
                    key == "fixture-key" and signature == "fixture-signature",
                "trusted_security_master_providers": frozenset({"fixture"}),
                "security_master_dataset_id": "cn-ashare-security-master-v1",
            }
        incomplete_batch = DataBatch(
            tuple(item for item in bars if item.code in {"600000", "000001"}),
            "fixture", "f" * 64, 50, "raw",
        )
        incomplete = screen_full_market(
            incomplete_batch, masters[:2], historical_attributes=attrs[:2], calendar_open=True,
            as_of=as_of, **signed_snapshot(masters[:2], attrs[:2]), etf_settlement={"510300": 1},
            config=FullMarketScreenConfig(universe=ScanConfig(
                include_etf=True, min_average_amount=1, min_listing_calendar_days=60,
                allowed_boards=("MAIN", "STAR", "CHINEXT", "BSE", "ETF"),
                require_board_rules=True,
            )),
        )
        self.assertEqual(incomplete.status, "BLOCKED_INCOMPLETE_UNIVERSE")
        self.assertFalse(incomplete.live_permission)
        complete = screen_full_market(
            batch, masters, historical_attributes=attrs, calendar_open=True,
            as_of=as_of, **signed_snapshot(masters, attrs),
            etf_settlement={"510300": 1}, etf_limit_pct={"510300": 0.10},
            config=FullMarketScreenConfig(universe=ScanConfig(
                include_etf=True, min_average_amount=1, min_listing_calendar_days=60,
                allowed_boards=("MAIN", "STAR", "CHINEXT", "BSE", "ETF"),
                require_board_rules=True,
            )),
        )
        self.assertEqual(complete.status, "RESEARCH_ONLY")
        missing_limit = screen_full_market(
            batch, masters, historical_attributes=attrs, calendar_open=True,
            as_of=as_of, **signed_snapshot(masters, attrs), etf_settlement={"510300": 1},
            config=FullMarketScreenConfig(universe=ScanConfig(
                include_etf=True, min_average_amount=1, min_listing_calendar_days=60,
                allowed_boards=("MAIN", "STAR", "CHINEXT", "BSE", "ETF"),
                require_board_rules=True,
            )),
        )
        self.assertEqual(missing_limit.status, "BLOCKED_INCOMPLETE_UNIVERSE")
        self.assertEqual(complete.etf_count, 1)
        self.assertGreaterEqual(complete.universe.eligible_count, 3)
        with self.assertRaises(ValueError):
            screen_full_market(
                batch, masters, historical_attributes=(), calendar_open=True, as_of=as_of,
                **signed_snapshot(masters, ()),
            )

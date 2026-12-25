import unittest
from datetime import date,datetime,timedelta,timezone
from qiyun.data_ingest import OHLCVBar,DataBatch
from qiyun.universe import SecurityMasterRecord,SecurityAttributePeriod,ScanConfig,scan_universe
TZ=timezone(timedelta(hours=8))
def make_batch(n=25,suspended_last=False):
    bars=[]; start=datetime(2026,1,1,15,tzinfo=TZ)
    for i in range(n):
        c=10*(1+.002*i); s=suspended_last and i==n-1
        bars.append(OHLCVBar("000001.SZ",start+timedelta(days=i),c,c*1.01,c*.99,c,0 if s else 1000000,0 if s else 50000000,"test_vendor","raw",s,False,False))
    return DataBatch(tuple(bars),"test_vendor","a"*64,len(bars),"raw")
def master(**kw):
    d=dict(code="000001.SZ",name="样例",exchange="SZSE",board="MAIN",industry="软件",listed_on=date(2020,1,1)); d.update(kw); return SecurityMasterRecord(**d)
class UniverseTests(unittest.TestCase):
    def test_scan_and_provenance(self):
        r=scan_universe(make_batch(),[master()],ScanConfig(min_average_amount=1000000))
        self.assertEqual(r.eligible_count,1); self.assertEqual(r.candidates[0].code,"000001.SZ")
        self.assertEqual(r.batch_sha256,"a"*64); self.assertIn("test_vendor",r.candidates[0].evidence[-1])
    def test_missing_master(self):
        self.assertEqual(scan_universe(make_batch(),[],ScanConfig(min_average_amount=1)).excluded["missing_master"],1)
    def test_st_excluded(self):
        self.assertEqual(scan_universe(make_batch(),[master(is_st=True)],ScanConfig(min_average_amount=1)).excluded["st"],1)
    def test_etf_excluded(self):
        self.assertEqual(scan_universe(make_batch(),[master(is_etf=True)],ScanConfig(min_average_amount=1)).excluded["etf"],1)
    def test_suspended_excluded(self):
        self.assertEqual(scan_universe(make_batch(suspended_last=True),[master()],ScanConfig(min_average_amount=1)).excluded["suspended"],1)
    def test_insufficient_history(self):
        self.assertEqual(scan_universe(make_batch(10),[master()],ScanConfig(lookback_sessions=9,min_history_sessions=11,min_average_amount=1)).excluded["insufficient_history"],1)
    def test_low_liquidity(self):
        self.assertEqual(scan_universe(make_batch(),[master()],ScanConfig(min_average_amount=100000000)).excluded["low_liquidity"],1)
    def test_delisted_security_is_included_before_effective_delisting_date(self):
        # Current inactive status must not erase a security from historical
        # universes before its recorded delisting date.
        batch = make_batch(20)
        record = master(active=False, delisted_on=date(2026, 1, 20))
        report = scan_universe(batch, [record], ScanConfig(lookback_sessions=19, min_history_sessions=20, min_average_amount=1))
        self.assertEqual(report.eligible_count, 1)
        self.assertEqual(report.candidates[0].code, "000001.SZ")

    def test_delisted_security_is_excluded_after_effective_delisting_date(self):
        batch = make_batch(25)
        record = master(active=False, delisted_on=date(2026, 1, 20))
        report = scan_universe(batch, [record], ScanConfig(min_average_amount=1))
        self.assertEqual(report.eligible_count, 0)
        self.assertEqual(report.excluded["inactive_or_not_listed"], 1)

    def test_inactive_security_without_delisting_date_fails_closed(self):
        report = scan_universe(
            make_batch(), [master(active=False)],
            ScanConfig(min_average_amount=1),
        )
        self.assertEqual(report.eligible_count, 0)
        self.assertEqual(report.excluded["inactive_or_not_listed"], 1)

    def test_security_master_rejects_non_boolean_status_flags(self):
        for field, value in (("active", "false"), ("is_st", 1), ("is_etf", "false")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "必须为bool"):
                master(**{field: value})

    def test_security_master_rejects_invalid_lifecycle_dates(self):
        with self.assertRaisesRegex(ValueError, "上市日期必须为date"):
            master(listed_on=datetime(2020, 1, 1, 15, tzinfo=TZ))
        with self.assertRaisesRegex(ValueError, "退市日期必须为date"):
            master(delisted_on="2026-01-01")


    def test_point_in_time_attributes_override_current_static_snapshot(self):
        batch = make_batch(20)
        record = master(is_st=True, industry="旧行业")
        history = [SecurityAttributePeriod(
            "000001.SZ", date(2026, 1, 1), None, "MAIN", "新行业",
            False, False, "exchange-history", "b" * 64,
        )]
        report = scan_universe(
            batch, [record], ScanConfig(lookback_sessions=19, min_history_sessions=20, min_average_amount=1),
            historical_attributes=history, require_point_in_time_attributes=True,
        )
        self.assertEqual(report.eligible_count, 1)
        self.assertEqual(report.candidates[0].industry, "新行业")
        self.assertIn("exchange-history", report.candidates[0].evidence[-2])

    def test_candidate_grade_scan_fails_closed_without_point_in_time_attributes(self):
        report = scan_universe(
            make_batch(), [master()], ScanConfig(min_average_amount=1),
            require_point_in_time_attributes=True,
        )
        self.assertEqual(report.eligible_count, 0)
        self.assertEqual(report.excluded["historical_attributes_missing"], 1)

    def test_point_in_time_st_status_excludes_historical_st_security(self):
        history = [SecurityAttributePeriod(
            "000001.SZ", date(2026, 1, 1), None, "MAIN", "软件",
            True, False, "exchange-history", "c" * 64,
        )]
        report = scan_universe(
            make_batch(), [master(is_st=False)], ScanConfig(min_average_amount=1),
            historical_attributes=history, require_point_in_time_attributes=True,
        )
        self.assertEqual(report.eligible_count, 0)
        self.assertEqual(report.excluded["st"], 1)

    def test_point_in_time_attribute_intervals_reject_overlap(self):
        history = [
            SecurityAttributePeriod("000001.SZ", date(2026, 1, 1), date(2026, 1, 20),
                                    "MAIN", "软件", False, False, "source", "d" * 64),
            SecurityAttributePeriod("000001.SZ", date(2026, 1, 19), None,
                                    "MAIN", "软件", False, False, "source", "e" * 64),
        ]
        with self.assertRaisesRegex(ValueError, "有效区间重叠"):
            scan_universe(make_batch(), [master()], historical_attributes=history)

    def test_point_in_time_attribute_gap_is_excluded(self):
        history = [SecurityAttributePeriod(
            "000001.SZ", date(2026, 1, 1), date(2026, 1, 10), "MAIN", "软件",
            False, False, "source", "f" * 64,
        )]
        report = scan_universe(
            make_batch(), [master()], ScanConfig(min_average_amount=1),
            historical_attributes=history, require_point_in_time_attributes=True,
        )
        self.assertEqual(report.eligible_count, 0)
        self.assertEqual(report.excluded["historical_attributes_missing"], 1)

    def test_duplicate_master(self):
        with self.assertRaisesRegex(ValueError,"重复代码"): scan_universe(make_batch(),[master(),master()])
    def test_naive_asof(self):
        with self.assertRaisesRegex(ValueError,"带时区"): scan_universe(make_batch(),[master()],as_of=datetime(2026,2,1))
    def test_asof_before_latest(self):
        with self.assertRaisesRegex(ValueError,"早于"): scan_universe(make_batch(),[master()],as_of=datetime(2026,1,1,tzinfo=TZ))
if __name__=="__main__": unittest.main()

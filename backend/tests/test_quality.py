import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from qiyun.data_ingest import OHLCVBar
from qiyun.quality import audit_coverage, reconcile_sources, require_research_grade

TZ=ZoneInfo("Asia/Shanghai")
def bar(source="a", code="000001.SZ", day=5, close=10.2, limit_up=False):
    return OHLCVBar(code,datetime(2026,1,day,15,tzinfo=TZ),10,10.5,9.8,close,
                    100000,1020000,source,"raw",False,limit_up,False)

class QualityTests(unittest.TestCase):
    def test_complete_coverage(self):
        r=audit_coverage([bar(day=5),bar(day=6)],["000001.SZ"],["2026-01-05","2026-01-06"],"a")
        self.assertTrue(r.complete); self.assertEqual(r.expected_rows,2)
    def test_missing_session_detected(self):
        r=audit_coverage([bar(day=5)],["000001.SZ"],["2026-01-05","2026-01-06"],"a")
        self.assertFalse(r.complete); self.assertEqual(len(r.missing),1)
    def test_unexpected_session_detected(self):
        r=audit_coverage([bar(day=7)],["000001.SZ"],["2026-01-05"],"a")
        self.assertEqual(len(r.unexpected),1)
    def test_duplicate_detected(self):
        r=audit_coverage([bar(),bar()],["000001.SZ"],["2026-01-05"],"a")
        self.assertEqual(len(r.duplicate_keys),1)
    def test_cross_source_equal(self):
        r=reconcile_sources([bar("a")],[bar("b")],"a","b")
        self.assertTrue(r.matched); self.assertEqual(r.compared_rows,1)
    def test_cross_source_price_mismatch(self):
        r=reconcile_sources([bar("a")],[bar("b",close=10.4)],"a","b")
        self.assertFalse(r.matched); self.assertTrue(r.mismatches)
    def test_cross_source_flag_mismatch(self):
        r=reconcile_sources([bar("a")],[bar("b",limit_up=True)],"a","b")
        self.assertFalse(r.matched)
        self.assertEqual(r.mismatches[0].category,"rule_flag_mismatch")
    def test_unmatched_rows_detected(self):
        r=reconcile_sources([bar("a")],[],"a","b")
        self.assertEqual(len(r.unmatched_a),1)
    def test_fail_closed_on_missing(self):
        r=audit_coverage([] ,["000001.SZ"],["2026-01-05"],"a")
        with self.assertRaisesRegex(ValueError,"覆盖不完整"): require_research_grade(r)
    def test_bad_tolerance_rejected(self):
        with self.assertRaises(ValueError): reconcile_sources([],[],"a","b",price_tolerance=-1)
if __name__=="__main__": unittest.main()

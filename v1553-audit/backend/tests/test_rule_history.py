import tempfile
import unittest
from datetime import date
from pathlib import Path
from qiyun.rule_history import HistoricalRule, HistoricalRuleStore

HASH = "a" * 64
class HistoricalRuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = HistoricalRuleStore(Path(self.tmp.name) / "rules.db")
    def tearDown(self): self.tmp.cleanup()
    def rule(self, kind="security_status", scope="security", key="600000.SH", start=date(2020,1,1), end=date(2020,12,31), value="NORMAL", source="official"):
        return HistoricalRule(kind, scope, key, start, end, value, source, HASH)
    def test_add_resolve_and_idempotency(self):
        r=self.rule(value="ST")
        self.assertEqual(self.store.add_rules([r]), (1,0))
        self.assertEqual(self.store.add_rules([r]), (0,1))
        self.assertEqual(self.store.resolve("security_status","security","600000.SH",date(2020,6,1),"official"),"ST")
    def test_outside_effective_range_unknown(self):
        self.store.add_rules([self.rule(value="ST")])
        self.assertIsNone(self.store.resolve("security_status","security","600000.SH",date(2021,1,1),"official"))
    def test_overlap_rejected_in_batch(self):
        with self.assertRaisesRegex(ValueError,"重叠"):
            self.store.add_rules([self.rule(),self.rule(start=date(2020,6,1),end=date(2021,1,1),value="ST")])
    def test_overlap_rejected_against_store(self):
        self.store.add_rules([self.rule()])
        with self.assertRaisesRegex(ValueError,"重叠"):
            self.store.add_rules([self.rule(start=date(2020,12,1),end=date(2021,1,1),value="ST")])
    def test_non_overlapping_versions(self):
        self.store.add_rules([self.rule(end=date(2020,6,30)),self.rule(start=date(2020,7,1),end=None,value="ST")])
        self.assertEqual(self.store.resolve("security_status","security","600000.SH",date(2020,6,30),"official"),"NORMAL")
        self.assertEqual(self.store.resolve("security_status","security","600000.SH",date(2020,7,1),"official"),"ST")
    def test_price_limit_rule_board_scope(self):
        r=self.rule("price_limit_pct","board","CHINEXT",value=0.2)
        self.store.add_rules([r])
        self.assertEqual(self.store.resolve("price_limit_pct","board","CHINEXT",date(2020,8,24),"official"),0.2)
    def test_type_and_scope_validation(self):
        with self.assertRaisesRegex(ValueError,"布尔值"):
            self.rule("suspension","security","600000.SH",value="yes")
        with self.assertRaisesRegex(ValueError,"board范围"):
            self.rule("price_limit_pct","security","600000.SH",value=0.1)
    def test_bad_hash_rejected(self):
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            HistoricalRule("security_status","security","600000.SH",date(2020,1,1),None,"NORMAL","official","bad")
    def test_coverage_requires_contiguous_intervals(self):
        self.store.add_rules([self.rule(end=date(2020,6,30)),self.rule(start=date(2020,7,2),end=date(2020,12,31),value="ST")])
        self.assertFalse(self.store.coverage("security_status","security","600000.SH",date(2020,1,1),date(2020,12,31),"official"))
        self.assertTrue(self.store.coverage("security_status","security","600000.SH",date(2020,1,1),date(2020,6,30),"official"))
    def test_sources_are_isolated(self):
        self.store.add_rules([self.rule(value="ST",source="vendor_a")])
        self.assertIsNone(self.store.resolve("security_status","security","600000.SH",date(2020,2,1),"vendor_b"))
        self.assertEqual(self.store.resolve("security_status","security","600000.SH",date(2020,2,1),"vendor_a"),"ST")

if __name__ == "__main__": unittest.main()

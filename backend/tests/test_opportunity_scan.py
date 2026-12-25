import unittest
from datetime import date, datetime, timedelta, timezone
from qiyun.data_ingest import OHLCVBar, DataBatch
from qiyun.universe import SecurityMasterRecord, ScanConfig
from qiyun.opportunity_scan import OpportunityScanConfig, scan_opportunities

TZ = timezone(timedelta(hours=8))
DAY = date(2026, 2, 2)

def master(code, industry="软件"):
    return SecurityMasterRecord(code, code, "SZSE", "MAIN", industry, date(2020,1,1))

def fixture(n=3):
    masters=[master(f"00000{i}.SZ", "软件" if i < 3 else "制造") for i in range(1,n+1)]
    bars=[]
    for m in masters:
        for i in range(25):
            p=10*(1+i*.002)
            bars.append(OHLCVBar(m.code, datetime.combine(DAY-timedelta(days=24-i),datetime.min.time(),TZ)+timedelta(hours=15),
                p,p*1.01,p*.99,p,1000000,50000000,"vendor","raw",False,False,False))
    batch=DataBatch(tuple(bars),"vendor","a"*64,len(bars),"raw")
    snap=[{"code":m.code,"change_pct":1.0,"amount":50000000,"suspended":False,"limit_up":False,"limit_down":False} for m in masters]
    return masters,batch,snap

class OpportunityScanTests(unittest.TestCase):
    def test_rank_and_provenance(self):
        masters,batch,snap=fixture()
        cfg=OpportunityScanConfig(ScanConfig(min_average_amount=1), min_market_coverage=1, min_sector_constituents=3)
        r=scan_opportunities(batch,masters,snap,cfg)
        self.assertEqual(r.decision_status,"RESEARCH_ONLY")
        self.assertEqual(r.coverage_ratio,1)
        self.assertEqual(r.opportunities[0].rank,1)
        self.assertIn("非收益预测",r.opportunities[0].evidence[-1])
        self.assertEqual(r.batch_sha256,"a"*64)
    def test_incomplete_coverage_blocks(self):
        masters,batch,snap=fixture()
        r=scan_opportunities(batch,masters,snap[:-1],OpportunityScanConfig(ScanConfig(min_average_amount=1),1.0,1))
        self.assertEqual(r.decision_status,"BLOCKED_INCOMPLETE_COVERAGE")
    def test_empty_snapshot_rejected(self):
        masters,batch,_=fixture()
        with self.assertRaisesRegex(ValueError,"快照为空"):
            scan_opportunities(batch,masters,[])
    def test_duplicate_snapshot_rejected(self):
        masters,batch,snap=fixture()
        with self.assertRaisesRegex(ValueError,"重复"):
            scan_opportunities(batch,masters,snap+[snap[0]])
    def test_unknown_security_rejected(self):
        masters,batch,snap=fixture()
        snap[0]={**snap[0],"code":"999999.SZ"}
        with self.assertRaisesRegex(ValueError,"未知代码"):
            scan_opportunities(batch,masters,snap)
    def test_snapshot_date_must_match_latest_bar(self):
        masters,batch,snap=fixture()
        b=max((bar for bar in batch.bars if bar.code==masters[0].code),key=lambda bar:bar.timestamp)
        later=OHLCVBar(b.code,b.timestamp+timedelta(days=1),b.open,b.high,b.low,b.close,b.volume,b.amount,b.source,b.adjustment_basis,b.suspended,b.limit_up,b.limit_down)
        mixed=DataBatch(batch.bars+(later,),batch.source,batch.sha256,len(batch.bars)+1,batch.adjustment_basis)
        snap[0]={**snap[0],"date":"2026-02-01"}
        with self.assertRaisesRegex(ValueError,"日期"):
            scan_opportunities(batch,masters,snap)
    def test_config_validation(self):
        with self.assertRaises(ValueError): OpportunityScanConfig(min_market_coverage=0)
    def test_nonlisted_snapshot_rejected(self):
        masters,batch,snap=fixture()
        from dataclasses import replace
        masters[0]=replace(masters[0],active=False)
        with self.assertRaisesRegex(ValueError,"非上市"):
            scan_opportunities(batch,masters,snap)

if __name__ == "__main__": unittest.main()

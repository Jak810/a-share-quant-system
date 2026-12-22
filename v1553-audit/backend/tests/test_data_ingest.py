import unittest
from qiyun.data_ingest import load_ohlcv_csv_text
H="code,timestamp,open,high,low,close,volume,amount,source,adjustment_basis,suspended,limit_up,limit_down\n"
R="000001.SZ,2026-01-05T15:00:00+08:00,10,10.5,9.8,10.2,100000,1020000,vendor_x,raw,false,false,false\n"
class DataIngestTests(unittest.TestCase):
 def test_provenance_hash_and_sort(self):
  b=load_ohlcv_csv_text(H+R,"vendor_x"); self.assertEqual(b.row_count,1); self.assertEqual(b.source,"vendor_x"); self.assertEqual(b.adjustment_basis,"raw"); self.assertEqual(len(b.sha256),64); self.assertEqual(b.bars[0].code,"000001.SZ")
 def test_naive_timestamp_rejected(self):
  with self.assertRaisesRegex(ValueError,"时区"): load_ohlcv_csv_text(H+R.replace("+08:00",""))
 def test_duplicate_rejected(self):
  with self.assertRaisesRegex(ValueError,"重复"): load_ohlcv_csv_text(H+R+R)
 def test_mixed_source_rejected(self):
  with self.assertRaisesRegex(ValueError,"多个数据来源"): load_ohlcv_csv_text(H+R+R.replace("000001.SZ","000002.SZ").replace("vendor_x","vendor_y"))
 def test_mixed_adjustment_rejected(self):
  with self.assertRaisesRegex(ValueError,"复权口径"): load_ohlcv_csv_text(H+R+R.replace("000001.SZ","000002.SZ").replace(",raw,",",forward,"))
 def test_invalid_ohlc_rejected(self):
  with self.assertRaisesRegex(ValueError,"OHLC"): load_ohlcv_csv_text(H+R.replace(",10,10.5,9.8,10.2,",",10,9.5,9.8,10.2,"))
 def test_suspension_volume_rejected(self):
  with self.assertRaisesRegex(ValueError,"停牌记录"): load_ohlcv_csv_text(H+R.replace(",false,false,false\n",",true,false,false\n"))
 def test_missing_limit_flag_rejected(self):
  with self.assertRaisesRegex(ValueError,"缺少必要字段"): load_ohlcv_csv_text(H.replace(",limit_down","")+R)
if __name__=="__main__": unittest.main()

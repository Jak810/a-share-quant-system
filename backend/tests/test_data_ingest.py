import unittest
from datetime import timedelta
from qiyun.data_ingest import DataBatch, OHLCVBar, load_ohlcv_csv_text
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
 def test_ohlcv_numeric_and_market_flags_are_strictly_typed(self):
  bar=load_ohlcv_csv_text(H+R).bars[0]
  with self.assertRaisesRegex(ValueError,"不得使用bool"):
   OHLCVBar(bar.code,bar.timestamp,True,bar.high,bar.low,bar.close,bar.volume,bar.amount,bar.source,bar.adjustment_basis,False,False,False)
  with self.assertRaisesRegex(ValueError,"标志必须为bool"):
   OHLCVBar(bar.code,bar.timestamp,bar.open,bar.high,bar.low,bar.close,bar.volume,bar.amount,bar.source,bar.adjustment_basis,1,False,False)
 def test_data_batch_rejects_forged_digest_and_row_count(self):
  batch=load_ohlcv_csv_text(H+R)
  with self.assertRaisesRegex(ValueError,"SHA-256"):
   DataBatch(batch.bars,batch.source,"not-a-digest",1,batch.adjustment_basis)
  with self.assertRaisesRegex(ValueError,"行数"):
   DataBatch(batch.bars,batch.source,batch.sha256,2,batch.adjustment_basis)
 def test_data_batch_sorts_rows_and_rejects_duplicate_keys(self):
  bar=load_ohlcv_csv_text(H+R).bars[0]
  later=OHLCVBar(bar.code,bar.timestamp+timedelta(days=1),bar.open,bar.high,bar.low,bar.close,bar.volume,bar.amount,bar.source,bar.adjustment_basis,bar.suspended,bar.limit_up,bar.limit_down)
  batch=DataBatch((later,bar),bar.source,"a"*64,2,bar.adjustment_basis)
  self.assertEqual(batch.bars,(bar,later))
  with self.assertRaisesRegex(ValueError,"重复"):
   DataBatch((bar,bar),bar.source,"a"*64,2,bar.adjustment_basis)
if __name__=="__main__": unittest.main()

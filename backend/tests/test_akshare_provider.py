from datetime import date
import unittest

from qiyun.akshare_provider import AkShareDailyProvider
from qiyun.market_store import BarRequest, ProviderTransportError


class FakeFrame:
    def __init__(self, rows): self.rows = rows
    def iterrows(self):
        return iter(enumerate(self.rows))


class FakeAkShare:
    def __init__(self, rows): self.rows = rows; self.calls = []
    def stock_zh_a_hist_em(self, **kwargs):
        self.calls.append(kwargs)
        return FakeFrame(self.rows)


class AkShareProviderTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"日期":"2026-12-18", "开盘":10, "最高":10.5, "最低":9.8,
                      "收盘":10.2, "成交量":1234, "成交额":1250000}]
        self.request = BarRequest(("600000",), date(2026,12,18), date(2026,12,18), "forward")
        self.flags = lambda code, day: {"suspended":False,"limit_up":False,"limit_down":False}

    def test_normalizes_adjustment_timezone_and_volume(self):
        fake = FakeAkShare(self.rows)
        provider = AkShareDailyProvider(fake, self.flags)
        bars = provider.fetch_bars(self.request)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].volume, 123400)
        self.assertEqual(bars[0].adjustment_basis, "forward")
        self.assertEqual(bars[0].timestamp.isoformat(), "2026-12-18T15:00:00+08:00")
        self.assertEqual(fake.calls[0]["adjust"], "qfq")

    def test_requires_explicit_historical_flags(self):
        provider = AkShareDailyProvider(FakeAkShare(self.rows), lambda c,d: {})
        with self.assertRaises(ValueError): provider.fetch_bars(self.request)

    def test_rejects_out_of_range_vendor_rows(self):
        fake = FakeAkShare([{**self.rows[0], "日期":"2026-12-21"}])
        provider = AkShareDailyProvider(fake, self.flags)
        with self.assertRaises(ValueError): provider.fetch_bars(self.request)

    def test_requires_flag_resolver(self):
        with self.assertRaises(ValueError): AkShareDailyProvider(FakeAkShare(self.rows))

    def test_raw_adjustment_mapping(self):
        fake = FakeAkShare(self.rows)
        provider = AkShareDailyProvider(fake, self.flags)
        req = BarRequest(("600000",), date(2026,12,18), date(2026,12,18), "raw")
        provider.fetch_bars(req)
        self.assertEqual(fake.calls[0]["adjust"], "")
    def test_rejects_noncallable_flag_resolver_and_vendor_method(self):
        with self.assertRaisesRegex(ValueError,"可调用"):
            AkShareDailyProvider(FakeAkShare(self.rows), object())
        with self.assertRaisesRegex(TypeError,"stock_zh_a_hist_em"):
            AkShareDailyProvider(object(), self.flags)

    def test_rejects_frame_without_public_row_iterator(self):
        class BadAkShare:
            def stock_zh_a_hist_em(self, **kwargs): return object()
        with self.assertRaisesRegex(TypeError,"iterrows"):
            AkShareDailyProvider(BadAkShare(), self.flags).fetch_bars(self.request)

    def test_vendor_transport_exception_is_classified_without_message_leak(self):
        class OfflineAkShare:
            def stock_zh_a_hist_em(self, **kwargs):
                raise RuntimeError("api_key=do-not-log")
        with self.assertRaises(ProviderTransportError) as caught:
            AkShareDailyProvider(OfflineAkShare(), self.flags).fetch_bars(self.request)
        self.assertNotIn("do-not-log", str(caught.exception))
        self.assertIn("RuntimeError", str(caught.exception))


if __name__ == "__main__": unittest.main()

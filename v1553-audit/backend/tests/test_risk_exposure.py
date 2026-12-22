from datetime import date, timedelta
from decimal import Decimal
import unittest

from qiyun.risk_exposure import (
    Component, ETFComponentSnapshot, Holding, build_exposure_snapshot,
)


class RiskExposureTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 21)
        self.stock_meta = {
            "600001.SH": Component("600001.SH", Decimal("1"), "银行", ("高股息",)),
            "600002.SH": Component("600002.SH", Decimal("1"), "电子", ("半导体",)),
        }
        self.etf = ETFComponentSnapshot(
            "510001.SH", self.today, "official-index-provider", "2026-12-21-v1",
            (Component("600001.SH", Decimal("0.6"), "银行", ("高股息",)),
             Component("600002.SH", Decimal("0.4"), "电子", ("半导体",))),
            Decimal("1"),
        )

    def test_etf_lookthrough_aggregates_same_underlying_as_direct_stock(self):
        result = build_exposure_snapshot(
            [Holding("600001.SH", "STOCK", 100), Holding("510001.SH", "ETF", 200)],
            {"510001.SH": self.etf}, security_metadata=self.stock_meta, as_of=self.today)
        self.assertTrue(result.valid)
        rows = {x.key: x.market_value for x in result.market_value.rows}
        self.assertEqual(rows["600001.SH"], Decimal("220.0"))
        self.assertEqual(rows["600002.SH"], Decimal("80.0"))
        sectors = {x.key: x.market_value for x in result.concentration.by_sector}
        self.assertEqual(sectors["银行"], Decimal("220.0"))

    def test_missing_etf_components_blocks_instead_of_zero(self):
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)], {}, as_of=self.today)
        self.assertFalse(result.valid)
        self.assertIn("未知暴露不得视为零", result.blockers[0])

    def test_stale_components_block(self):
        stale = ETFComponentSnapshot("510001.SH", self.today - timedelta(days=8), "src", "v1",
            self.etf.components, Decimal("1"))
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
                                         {"510001.SH": stale}, as_of=self.today)
        self.assertFalse(result.valid)
        self.assertIn("过期", result.blockers[0])

    def test_future_dated_components_block(self):
        future = ETFComponentSnapshot("510001.SH", self.today + timedelta(days=1), "src", "v1",
            self.etf.components, Decimal("1"))
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
                                         {"510001.SH": future}, as_of=self.today)
        self.assertFalse(result.valid)

    def test_insufficient_reported_coverage_blocks(self):
        low = ETFComponentSnapshot("510001.SH", self.today, "src", "v1", self.etf.components,
                                   Decimal("0.95"))
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
                                         {"510001.SH": low}, as_of=self.today)
        self.assertFalse(result.valid)
        self.assertIn("覆盖率不足", result.blockers[0])

    def test_component_weights_not_one_block(self):
        bad = ETFComponentSnapshot("510001.SH", self.today, "src", "v1",
            (Component("600001.SH", Decimal("0.6"), "银行"),), Decimal("1"))
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
                                         {"510001.SH": bad}, as_of=self.today)
        self.assertFalse(result.valid)
        self.assertIn("权重合计", result.blockers[0])

    def test_duplicate_underlying_components_are_aggregated(self):
        duplicate = ETFComponentSnapshot("510001.SH", self.today, "src", "v1",
            (Component("600001.SH", Decimal("0.5"), "银行"),
             Component("600001.SH", Decimal("0.5"), "银行")), Decimal("1"))
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
                                         {"510001.SH": duplicate}, as_of=self.today)
        self.assertTrue(result.valid)
        self.assertEqual(result.market_value.rows[0].market_value, Decimal("100.0"))

    def test_stock_missing_classification_blocks(self):
        result = build_exposure_snapshot([Holding("600001.SH", "STOCK", 100)], {}, as_of=self.today)
        self.assertFalse(result.valid)
        self.assertIn("缺少可信行业/主题元数据", result.blockers[0])

    def test_unknown_sector_is_explicitly_reported(self):
        meta = {"600001.SH": Component("600001.SH", Decimal("1"), None, ())}
        result = build_exposure_snapshot([Holding("600001.SH", "STOCK", 100)], {},
                                         security_metadata=meta, as_of=self.today)
        self.assertTrue(result.valid)
        self.assertEqual(result.concentration.unknown_sector_codes, ("600001.SH",))
        self.assertFalse(result.concentration.complete)
        self.assertTrue(result.warnings)

    def test_duplicate_holding_rows_block(self):
        with self.assertRaisesRegex(ValueError, "重复持仓"):
            build_exposure_snapshot([Holding("600001.SH", "STOCK", 10),
                                     Holding("600001.SH", "STOCK", 20)], {}, as_of=self.today)

    def test_bool_and_nan_values_rejected(self):
        with self.assertRaises(ValueError):
            Holding("600001.SH", "STOCK", True)
        with self.assertRaises(ValueError):
            Component("600001.SH", Decimal("NaN"), "银行")

    def test_component_weight_over_one_rejected(self):
        with self.assertRaisesRegex(ValueError, "不得超过100%"):
            Component("600001.SH", Decimal("1.01"), "银行")

    def test_market_value_and_concentration_are_separate_ledgers(self):
        result = build_exposure_snapshot([Holding("600001.SH", "STOCK", 100)], {},
            security_metadata=self.stock_meta, as_of=self.today)
        self.assertIsNot(result.market_value, result.concentration)
        self.assertEqual(result.market_value.total_market_value, Decimal("100"))

    def test_snapshot_digest_changes_with_component_version(self):
        one = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
            {"510001.SH": self.etf}, as_of=self.today)
        changed = ETFComponentSnapshot("510001.SH", self.today, "official-index-provider", "v2",
            self.etf.components, Decimal("1"))
        two = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
            {"510001.SH": changed}, as_of=self.today)
        self.assertNotEqual(one.market_value.source_digest, two.market_value.source_digest)

    def test_minimum_coverage_threshold_is_independent_of_weight_closure(self):
        partial_report = ETFComponentSnapshot("510001.SH", self.today, "src", "v1",
            self.etf.components, Decimal("0.98"))
        result = build_exposure_snapshot([Holding("510001.SH", "ETF", 100)],
            {"510001.SH": partial_report}, as_of=self.today)
        self.assertTrue(result.valid)


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path
from decimal import Decimal
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.models import Account, Position, RiskConfig
from qiyun.portfolio import CorrelationPair
from qiyun.portfolio_risk import assess_portfolio_risk


class PortfolioRiskTests(unittest.TestCase):
    def test_sector_and_total_exposure_are_aggregated(self):
        account = Account(1_000_000, 500_000, (
            Position("A", 10000, 20, 20), Position("B", 10000, 30, 30),
        ))
        report = assess_portfolio_risk(account, {"A": "科技", "B": "科技"})
        self.assertTrue(report.valid)
        self.assertAlmostEqual(report.total_exposure, .5)
        self.assertEqual(report.sector_exposures[0].sector, "科技")
        self.assertAlmostEqual(report.sector_exposures[0].asset_weight, .5)
        self.assertTrue(any("行业 科技" in w for w in report.warnings))

    def test_exposure_above_configured_limit_blocks_research(self):
        account = Account(1_000_000, 400_000, (Position("A", 6000, 100, 100),))
        report = assess_portfolio_risk(account, {"A": "金融"}, config=RiskConfig(max_total_exposure=.5))
        self.assertFalse(report.valid)
        self.assertFalse(report.allowed_for_research)
        self.assertTrue(any("总敞口" in b for b in report.blockers))

    def test_missing_sector_is_explicit_not_imputed(self):
        account = Account(1_000_000, 800_000, (Position("A", 2000, 100, 100),))
        report = assess_portfolio_risk(account, {})
        self.assertEqual(report.unknown_sector_symbols, ("A",))
        self.assertEqual(report.sector_exposures, ())
        self.assertTrue(any("行业分类" in w for w in report.warnings))

    def test_high_correlation_warning_only_for_held_names(self):
        account = Account(1_000_000, 800_000, (
            Position("A", 1000, 100, 100), Position("B", 1000, 100, 100),
        ))
        pair = CorrelationPair("A", "B", 30, .91, "高正相关")
        other = CorrelationPair("A", "C", 30, .99, "高正相关")
        report = assess_portfolio_risk(account, {"A": "科技", "B": "消费"}, [pair, other])
        self.assertEqual(report.high_correlation_pairs, (pair,))
        self.assertTrue(any("高正相关" in w for w in report.warnings))

    def test_invalid_or_duplicate_positions_block(self):
        account = Account(1_000_000, 900_000, (
            Position("A", 100, 10, 10), Position("A", 100, 10, 10),
        ))
        report = assess_portfolio_risk(account, {"A": "科技"})
        self.assertFalse(report.valid)
        self.assertTrue(any("重复" in b for b in report.blockers))

    def test_missing_market_price_blocks(self):
        account = Account(1_000_000, 900_000, (Position("A", 100, 10, None),))
        report = assess_portfolio_risk(account, {"A": "科技"})
        self.assertFalse(report.valid)
        self.assertTrue(any("现价" in b for b in report.blockers))

    def test_cash_and_asset_inconsistency_blocks(self):
        account = Account(1_000_000, 1_100_000, ())
        report = assess_portfolio_risk(account, {})
        self.assertFalse(report.valid)
        self.assertTrue(report.blockers)

    def test_hhi_reports_concentration(self):
        account = Account(1_000_000, 700_000, (
            Position("A", 1000, 100, 100), Position("B", 1000, 100, 100),
        ))
        report = assess_portfolio_risk(account, {"A": "甲", "B": "乙"})
        self.assertAlmostEqual(report.concentration_hhi, .02)

    def test_threshold_validation(self):
        account = Account(1_000_000, 1_000_000, ())
        with self.assertRaises(ValueError):
            assess_portfolio_risk(account, {}, max_sector_exposure=0)

    def test_decimal_thresholds_are_supported(self):
        account = Account(1_000_000, 1_000_000, ())
        report = assess_portfolio_risk(
            account, {}, max_sector_exposure=Decimal("0.3"),
            high_correlation_threshold=Decimal("0.8"),
        )
        self.assertTrue(report.valid)

    def test_invalid_correlation_object_blocks_without_exception(self):
        account = Account(1_000_000, 1_000_000, ())
        report = assess_portfolio_risk(account, {}, correlations=[None])
        self.assertFalse(report.valid)
        self.assertIn("相关性数据无效", report.blockers)

    def test_aggregate_overflow_blocks_with_finite_report_fields(self):
        account = Account(1e308, 0, (
            Position("A", 9_000_000_000_000_000_000, 1, 1e289),
            Position("B", 9_000_000_000_000_000_000, 1, 1e289),
        ))
        report = assess_portfolio_risk(account, {})
        self.assertFalse(report.valid)
        self.assertIsNone(report.total_exposure)
        self.assertTrue(any("计算结果无效" in blocker for blocker in report.blockers))

    def test_concentration_overflow_blocks_without_leaking_exception(self):
        account = Account(1e-200, 0, (Position("A", 100, 1, 1e100),))
        report = assess_portfolio_risk(account, {"A": "科技"})
        self.assertFalse(report.valid)
        self.assertIsNone(report.concentration_hhi)
        self.assertTrue(any("集中度计算结果无效" in blocker for blocker in report.blockers))

    def test_large_finite_account_values_are_not_rejected_by_tolerance_overflow(self):
        report = assess_portfolio_risk(Account(1.7e308, 1.7e308), {})
        self.assertTrue(report.valid)


if __name__ == "__main__":
    unittest.main()

from datetime import date, timedelta
from decimal import Decimal
import unittest

from qiyun.risk_exposure import Component, ETFComponentSnapshot, Holding
from qiyun.unified_portfolio_risk import (
    CorrelationObservation, LiquidityObservation, UnifiedPortfolioRiskLimits,
    assess_unified_portfolio_risk,
)


class UnifiedPortfolioRiskTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 12, 21)
        self.meta = {
            "600001.SH": Component("600001.SH", 1, "银行", ("高股息",)),
            "600002.SH": Component("600002.SH", 1, "电子", ("半导体",)),
        }
        self.etf = ETFComponentSnapshot("510001.SH", self.day, "index-source", "v1", (
            Component("600001.SH", Decimal("0.6"), "银行", ("高股息",)),
            Component("600002.SH", Decimal("0.4"), "电子", ("半导体",))), Decimal("1"))

    def _liquidity(self, values=None):
        values = values or {"600001.SH": 1_000_000, "600002.SH": 1_000_000}
        return {code: LiquidityObservation(code, amount, self.day, "market-data", 60)
                for code, amount in values.items()}

    def _corr(self, value=Decimal("0.2")):
        return [CorrelationObservation("600001.SH", "600002.SH", value, 60, self.day)]

    def test_direct_stock_and_etf_underlying_are_aggregated(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 100), Holding("510001.SH", "ETF", 200)],
            {"510001.SH": self.etf}, security_metadata=self.meta,
            liquidity=self._liquidity(), correlations=self._corr(), as_of=self.day,
            limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.80"),
                max_theme_weight=Decimal("0.80"), max_correlation_cluster_weight=Decimal("0.90")))
        self.assertTrue(report.valid, report.blockers)
        rows = {r.key: r.market_value for r in report.exposure.market_value.rows}
        self.assertEqual(rows["600001.SH"], Decimal("220.0"))
        self.assertEqual(rows["600002.SH"], Decimal("80.0"))

    def test_sector_concentration_breach_blocks(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 80), Holding("600002.SH", "STOCK", 20)], {},
            security_metadata=self.meta, liquidity=self._liquidity(), correlations=self._corr(),
            as_of=self.day, limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.70")))
        self.assertFalse(report.valid)
        self.assertTrue(report.sector_breaches)

    def test_theme_concentration_breach_blocks(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 80), Holding("600002.SH", "STOCK", 20)], {},
            security_metadata=self.meta, liquidity=self._liquidity(), correlations=self._corr(),
            as_of=self.day, limits=UnifiedPortfolioRiskLimits(max_theme_weight=Decimal("0.70")))
        self.assertFalse(report.valid)
        self.assertTrue(report.theme_breaches)

    def test_high_correlation_cluster_is_aggregated(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 60), Holding("600002.SH", "STOCK", 40)], {},
            security_metadata=self.meta, liquidity=self._liquidity(), correlations=self._corr(Decimal("0.95")),
            as_of=self.day, limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.90"),
                max_theme_weight=Decimal("0.90"), max_correlation_cluster_weight=Decimal("0.80")))
        self.assertFalse(report.valid)
        self.assertEqual(report.correlation_clusters, (("600001.SH", "600002.SH"),))

    def test_missing_correlation_pair_blocks(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 50), Holding("600002.SH", "STOCK", 50)], {},
            security_metadata=self.meta, liquidity=self._liquidity(), correlations=(), as_of=self.day)
        self.assertFalse(report.valid)
        self.assertTrue(any("相关性矩阵不完整" in x for x in report.blockers))

    def test_stale_correlation_blocks(self):
        corr = [CorrelationObservation("600001.SH", "600002.SH", Decimal("0.2"), 60,
                                       self.day - timedelta(days=4))]
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 50), Holding("600002.SH", "STOCK", 50)], {},
            security_metadata=self.meta, liquidity=self._liquidity(), correlations=corr, as_of=self.day)
        self.assertFalse(report.valid)

    def test_liquidity_exit_days_breach_blocks(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 1_000_000)], {},
            security_metadata=self.meta, liquidity=self._liquidity({"600001.SH": 100_000}),
            correlations=(), as_of=self.day,
            limits=UnifiedPortfolioRiskLimits(max_liquidation_days=Decimal("5")))
        self.assertFalse(report.valid)
        self.assertTrue(report.liquidity_breaches)

    def test_missing_liquidity_blocks(self):
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 100)], {}, security_metadata=self.meta,
            liquidity={}, correlations=(), as_of=self.day)
        self.assertFalse(report.valid)
        self.assertTrue(any("缺少有效流动性" in x for x in report.blockers))

    def test_unknown_classification_blocks_unified_gate(self):
        meta = {"600001.SH": Component("600001.SH", 1, None, ())}
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 100)], {}, security_metadata=meta,
            liquidity=self._liquidity({"600001.SH": 1_000_000}), correlations=(), as_of=self.day)
        self.assertFalse(report.valid)
        self.assertTrue(any("分类不完整" in x for x in report.blockers))

    def test_classification_conflict_between_direct_and_etf_blocks(self):
        conflicting = ETFComponentSnapshot("510001.SH", self.day, "src", "v2", (
            Component("600001.SH", Decimal("0.5"), "电子", ("半导体",)),
            Component("600002.SH", Decimal("0.5"), "电子", ("半导体",))), Decimal("1"))
        report = assess_unified_portfolio_risk(
            [Holding("600001.SH", "STOCK", 100), Holding("510001.SH", "ETF", 100)],
            {"510001.SH": conflicting}, security_metadata=self.meta,
            liquidity=self._liquidity(), correlations=self._corr(), as_of=self.day)
        self.assertFalse(report.valid)
        self.assertTrue(any("分类冲突" in x for x in report.blockers))

    def test_evidence_digest_is_deterministic_and_sensitive_to_limits(self):
        args = dict(holdings=[Holding("600001.SH", "STOCK", 100)], etf_components={},
                    security_metadata=self.meta, liquidity=self._liquidity({"600001.SH": 1_000_000}),
                    correlations=(), as_of=self.day)
        a = assess_unified_portfolio_risk(**args)
        b = assess_unified_portfolio_risk(**args)
        c = assess_unified_portfolio_risk(**args,
            limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.25")))
        self.assertEqual(a.evidence_digest, b.evidence_digest)
        self.assertNotEqual(a.evidence_digest, c.evidence_digest)

    def test_invalid_correlation_range_rejected(self):
        with self.assertRaises(ValueError):
            CorrelationObservation("600001.SH", "600002.SH", Decimal("1.1"), 60, self.day)


if __name__ == "__main__":
    unittest.main()

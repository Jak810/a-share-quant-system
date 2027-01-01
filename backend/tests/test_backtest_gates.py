import unittest
from datetime import date, datetime, timezone

from qiyun.backtest_gates import evaluate_backtest_credibility
from qiyun.data_quality import DatasetQualityEvidence
from qiyun.market_rules import resolve_instrument_rule, validate_order_quantity
from qiyun.universe import SecurityAttributePeriod, SecurityMasterRecord


UTC = timezone.utc
SHA = "a" * 64


def quality(**overrides):
    payload = dict(
        dataset_sha256=SHA, observation_count=10, duplicate_observation_count=0,
        missing_observation_count=0, invalid_price_volume_count=0,
        timestamp_regression_count=0, future_available_at_count=0,
        security_coverage_ratio=1.0, source_lineage_verified=True,
        corporate_actions_point_in_time=True, trading_calendar_verified=True,
    )
    payload.update(overrides)
    return DatasetQualityEvidence(**payload)


class MarketRuleTests(unittest.TestCase):
    def test_star_and_st_rules_require_explicit_board_and_status(self):
        star = resolve_instrument_rule(
            code="688001.SH", board="STAR", is_etf=False, is_st=False,
            as_of=date(2026, 1, 5), source="fixture-master",
        )
        self.assertEqual(star.lot_size, 200)
        self.assertEqual(star.limit_pct, 0.20)
        st = resolve_instrument_rule(
            code="600000.SH", board="MAIN", is_etf=False, is_st=True,
            as_of=date(2026, 1, 5), source="fixture-master",
        )
        self.assertEqual(st.limit_pct, 0.05)
        with self.assertRaisesRegex(ValueError, "未知板块"):
            resolve_instrument_rule(
                code="600000.SH", board="UNKNOWN", is_etf=False, is_st=False,
                as_of=date(2026, 1, 5), source="fixture-master",
            )
        validate_order_quantity(200, star, side="buy")
        with self.assertRaises(ValueError):
            validate_order_quantity(100, star, side="buy")


class BacktestGateTests(unittest.TestCase):
    def test_candidate_grade_requires_quality_pit_and_survivorship_evidence(self):
        master = [SecurityMasterRecord(
            "600000.SH", "浦发银行", "SSE", "MAIN", "银行",
            date(1999, 11, 10), None, False, False, True,
        )]
        attrs = [SecurityAttributePeriod(
            "600000.SH", date(1999, 11, 10), None, "MAIN", "银行",
            False, False, "fixture", SHA,
        )]
        bars = [datetime(2026, 1, day, 15, tzinfo=UTC) for day in range(1, 4)]
        blocked = evaluate_backtest_credibility(
            quality=None, signal_times=bars[:1], bar_times=bars,
            universe_as_of=date(2026, 1, 3), security_master=master,
            historical_attributes=None, includes_delisted=False,
            corporate_actions_point_in_time=False,
            execution_model="simplified_daily_open",
            auction_evidence_present=False, synthetic_fixture=True,
        )
        self.assertFalse(blocked.candidate_grade)
        self.assertIn("DATA_QUALITY_EVIDENCE_MISSING", blocked.blockers)
        self.assertIn("SURVIVORSHIP_BIAS_UNCONTROLLED", blocked.blockers)
        passed = evaluate_backtest_credibility(
            quality=quality(), signal_times=bars[:1], bar_times=bars,
            universe_as_of=date(2026, 1, 3), security_master=master,
            historical_attributes=attrs, includes_delisted=True,
            corporate_actions_point_in_time=True,
            execution_model="simplified_daily_open",
            auction_evidence_present=False, synthetic_fixture=True,
        )
        self.assertTrue(passed.candidate_grade)
        self.assertTrue(any("合成" in note for note in passed.notes))

    def test_lookahead_and_missing_auction_evidence_fail_closed(self):
        bars = [datetime(2026, 1, 1, 15, tzinfo=UTC), datetime(2026, 1, 2, 15, tzinfo=UTC)]
        report = evaluate_backtest_credibility(
            quality=quality(),
            signal_times=[datetime(2026, 1, 3, 15, tzinfo=UTC)],
            bar_times=bars, universe_as_of=None, security_master=None,
            historical_attributes=None, includes_delisted=True,
            corporate_actions_point_in_time=True,
            execution_model="call_auction_evidence",
            auction_evidence_present=False, synthetic_fixture=True,
        )
        self.assertIn("LOOKAHEAD_SIGNAL_AFTER_LAST_BAR", report.blockers)
        self.assertIn("AUCTION_EVIDENCE_MISSING", report.blockers)

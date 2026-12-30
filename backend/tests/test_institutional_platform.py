import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.autonomous_research import (
    FailedExperimentMemory, STRATEGY_FAMILIES, flag_deterioration, run_family_baseline,
)
from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.backtest_repro import build_backtest_manifest, evaluate_research_backtest, layered_returns
from qiyun.data_ingest import OHLCVBar
from qiyun.market_data_platform import MarketDataPlatform, classify_session, quality_score
from qiyun.models import AuthorizationStage
from qiyun.paper_admission import (
    PaperAdmissionRegistry, evaluate_paper_admission, load_paper_admission_criteria,
)
from qiyun.research_governance import RankedCandidate
from qiyun.unified_risk_runtime import UnifiedRiskRuntime

from test_research_governance import candidate


UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[2]


def ohlcv(day, close=10.0, source="fixture"):
    stamp = datetime(2026, 1, day, 15, 0, tzinfo=UTC)
    return OHLCVBar("600000", stamp, close, close, close, close, 1000, 10000,
                    source, "raw", False, False, False)


class MarketDataPlatformTests(unittest.TestCase):
    def test_snapshot_versions_quality_and_session_classification(self):
        bars = [ohlcv(1), ohlcv(2)]
        expected = [("600000", date(2026, 1, 1)), ("600000", date(2026, 1, 2))]
        with tempfile.TemporaryDirectory() as tmp:
            platform = MarketDataPlatform(Path(tmp) / "snapshots.sqlite")
            first = platform.register_snapshot(
                snapshot_id="daily-a", bars=bars, expected_observations=expected,
                source="fixture", as_of=datetime(2026, 1, 2, 16, tzinfo=UTC),
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                trading_calendar_verified=True, future_available_at_count=0,
            )
            second = platform.register_snapshot(
                snapshot_id="daily-a", bars=bars, expected_observations=expected,
                source="fixture", as_of=datetime(2026, 1, 2, 17, tzinfo=UTC),
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                trading_calendar_verified=True, future_available_at_count=0,
            )
            self.assertEqual(first.version, 1)
            self.assertEqual(second.version, 2)
            self.assertGreater(first.quality_score, 0.9)
            self.assertEqual(platform.get_snapshot(first.snapshot_id).dataset_sha256, first.dataset_sha256)
        china = timezone(timedelta(hours=8))
        self.assertEqual(classify_session(datetime(2026, 1, 5, 9, 20, tzinfo=china)), "opening_auction")
        self.assertEqual(classify_session(datetime(2026, 1, 5, 14, 58, tzinfo=china)), "closing_auction")

    def test_missing_calendar_coverage_lowers_candidate_quality(self):
        bars = [ohlcv(1)]
        expected = [("600000", date(2026, 1, 1)), ("600000", date(2026, 1, 2))]
        with tempfile.TemporaryDirectory() as tmp:
            record = MarketDataPlatform(Path(tmp) / "gap.sqlite").register_snapshot(
                snapshot_id="gap", bars=bars, expected_observations=expected,
                source="fixture", as_of=datetime(2026, 1, 2, 16, tzinfo=UTC),
                source_lineage_verified=True, corporate_actions_point_in_time=True,
                trading_calendar_verified=True, future_available_at_count=0,
            )
            self.assertIn("COVERAGE_INCOMPLETE", record.quality_blockers)
            self.assertLess(record.quality_score, 1.0)


class BacktestReproTests(unittest.TestCase):
    def test_manifest_and_layered_returns_keep_executable_layer_optional(self):
        manifest = build_backtest_manifest(
            dataset_sha256="a" * 64, code_sha256="b" * 64,
            parameters={"fast": 5}, execution_assumptions={"model": "simplified_daily_open"},
        )
        again = build_backtest_manifest(
            dataset_sha256="a" * 64, code_sha256="b" * 64,
            parameters={"fast": 5}, execution_assumptions={"model": "simplified_daily_open"},
        )
        self.assertEqual(manifest.manifest_sha256, again.manifest_sha256)
        layers = layered_returns(
            theoretical=[0.01, 0.02], simulated_execution=[0.005, 0.01],
            executable_market=None,
        )
        self.assertIsNone(layers["executable_market"])
        self.assertGreater(layers["theoretical"], layers["simulated_execution"])
        stamps = [datetime(2026, 1, day, 15, tzinfo=UTC) for day in range(1, 13)]
        result = evaluate_research_backtest(
            manifest=manifest, timestamps=stamps,
            theoretical_returns=[0.01] * 12, simulated_returns=[0.005] * 12,
            turnover=[0.1] * 12, train_size=4, validation_size=2, test_size=2,
            benchmark_label="neutral", volatility20=0.01,
        )
        self.assertGreaterEqual(result.walk_forward_folds, 1)
        self.assertIsNone(result.executable_market_return)
        self.assertTrue(any("合成" in note for note in result.notes))


class AutonomousResearchAndPaperAdmissionTests(unittest.TestCase):
    def test_failed_fingerprint_is_not_repeated_without_new_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = FailedExperimentMemory(Path(tmp) / "memory.sqlite")
            fingerprint = memory.fingerprint("trend", {"fast": 5}, "c" * 64)
            now = datetime(2026, 1, 5, tzinfo=UTC)
            memory.record(fingerprint, "trend", "FAILED", "d" * 64, "oos_fail", now)
            self.assertTrue(memory.should_skip(fingerprint, "d" * 64))
            self.assertFalse(memory.should_skip(fingerprint, "e" * 64))
        self.assertIn("statistical_arbitrage", STRATEGY_FAMILIES)
        bars = [
            HistoricalBar("600000", datetime(2025, 1, 1, 15, tzinfo=UTC) + timedelta(days=i),
                          10 + i * 0.1, 10 + i * 0.1, "fixture")
            for i in range(30)
        ]
        self.assertIsInstance(run_family_baseline("trend", bars, FeeSchedule(0, 0, 0, 0)), float)
        pair = bars + [
            HistoricalBar("000001", bar.timestamp, bar.close * 0.9, bar.close * 0.9, "fixture")
            for bar in bars
        ]
        short_pair = pair[:10] + [
            HistoricalBar("000001", bar.timestamp, bar.close * 0.9, bar.close * 0.9, "fixture")
            for bar in bars[:10]
        ]
        with self.assertRaisesRegex(ValueError, "样本不足"):
            run_family_baseline("statistical_arbitrage", short_pair, FeeSchedule(0, 0, 0, 0))
        self.assertIsInstance(run_family_baseline("statistical_arbitrage", pair, FeeSchedule(0, 0, 0, 0)), float)
        self.assertIn("SHARPE_DETERIORATION", flag_deterioration(
            recent_sharpe=0.2, baseline_sharpe=1.0, recent_drawdown=0.1, max_drawdown=0.2,
        ))

    def test_objective_criteria_admit_paper_but_live_grant_is_blocked(self):
        criteria = load_paper_admission_criteria(ROOT / "config" / "paper_admission.json")
        item = candidate("alpha")
        ranking = RankedCandidate("alpha", 0.01, item.pbo, item.oos_sharpe, True, (), 1, False)
        passed, blockers = evaluate_paper_admission(item, ranking, criteria)
        self.assertTrue(passed, blockers)
        with tempfile.TemporaryDirectory() as tmp:
            registry = PaperAdmissionRegistry(Path(tmp) / "paper.sqlite")
            result = registry.admit_paper(item, ranking, criteria, now=datetime(2026, 12, 23, 12, tzinfo=UTC))
            self.assertTrue(result["paper_trading"])
            self.assertFalse(result["live_permission"])
            with self.assertRaisesRegex(PermissionError, "人工授权"):
                registry.grant_live_permission(item)


class UnifiedRiskRuntimeTests(unittest.TestCase):
    def test_paper_runtime_requires_versioned_policy_and_respects_hard_caps(self):
        runtime = UnifiedRiskRuntime(ROOT / "config" / "risk.paper.json", stage=AuthorizationStage.PAPER)
        decision = runtime.size_research_or_paper(
            cash=100000, equity=100000, price=10, stop_distance_pct=0.05,
            fees=FeeSchedule(0, 0, 0, 0), benchmark_label="risk_on", volatility20=0.01,
        )
        self.assertGreaterEqual(decision.shares, 100)
        self.assertEqual(decision.policy_id, "ASHARE-PAPER-RISK")
        self.assertFalse(decision.live_permission)
        self.assertTrue(decision.hard_limits_applied)
        defensive = runtime.size_research_or_paper(
            cash=100000, equity=100000, price=10, stop_distance_pct=0.05,
            fees=FeeSchedule(0, 0, 0, 0), benchmark_label="risk_off", volatility20=0.01,
        )
        self.assertEqual(defensive.shares, 0)
        self.assertEqual(runtime.recover_risk_budget(current_drawdown=0.20, recovered=False), 0.0)

    def test_live_stage_rejects_unapproved_draft_policy(self):
        with self.assertRaises(ValueError):
            UnifiedRiskRuntime(ROOT / "config" / "risk.json", stage=AuthorizationStage.MANUAL_LIVE)

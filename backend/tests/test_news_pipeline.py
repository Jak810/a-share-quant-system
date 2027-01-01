import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from qiyun.autonomous_research import run_autonomous_research
from qiyun.backtest import BacktestOrder, FeeSchedule, HistoricalBar
from qiyun.ledger import Side
from qiyun.news_adapters import adapter_status, collect_from_adapter
from qiyun.news_event_registry import GlobalNewsEventRegistry
from qiyun.news_pipeline import (
    NewsResearchSignal, UnavailableTranslator, adapter_availability_report,
    analyze_and_record_event, evaluate_news_predictions, ingest_normalized_article,
    map_a_share_impacts, news_long_only_orders, normalize_article, replay_news_research,
    run_news_ablation,
)
from qiyun.strategy_evolution import StrategyEvolutionRegistry
from qiyun.unified_risk_runtime import UnifiedRiskRuntime
from qiyun.models import AuthorizationStage


UTC = timezone.utc
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def bars_up():
    out = []
    start = datetime(2026, 12, 1, 15, tzinfo=UTC)
    for index in range(20):
        stamp = start + timedelta(days=index)
        out.append(HistoricalBar("600000", stamp, 10 + index * 0.2, 10 + index * 0.2, "fixture"))
        out.append(HistoricalBar("000001", stamp, 12 - index * 0.05, 12 - index * 0.05, "fixture"))
    return out


class NewsAdapterTests(unittest.TestCase):
    def test_paid_wires_fail_closed_and_availability_is_reported(self):
        report = {row["adapter_id"]: row["availability"] for row in adapter_availability_report()}
        self.assertEqual(report["reuters"], "blocked_license")
        self.assertEqual(report["bloomberg"], "blocked_license")
        self.assertEqual(report["financial_times"], "blocked_license")
        self.assertEqual(report["sse_announcements"], "blocked_on_data")
        with self.assertRaises(PermissionError):
            collect_from_adapter("reuters")
        with self.assertRaises(PermissionError):
            collect_from_adapter("bloomberg")
        self.assertEqual(adapter_status("allowlisted_rss").availability, "available_metadata_only")

    def test_allowlisted_rss_collects_metadata_only(self):
        feed = (
            b'<?xml version="1.0"?><rss version="2.0"><channel><item>'
            b"<title>PBOC notice</title><link>https://www.gov.cn/story/1</link>"
            b"<pubDate>Tue, 22 Dec 2026 10:00:00 +0000</pubDate>"
            b"<description>Summary only</description></item></channel></rss>"
        )
        rows = collect_from_adapter(
            "official_government",
            feed_url="https://www.gov.cn/rss.xml",
            allowed_domains=("gov.cn",),
            fetcher=lambda *_: feed,
        )
        self.assertEqual(rows[0]["title"], "PBOC notice")
        self.assertFalse(rows[0]["raw_text_persisted"])
        with self.assertRaises(ValueError):
            collect_from_adapter("official_government", allowed_domains=("gov.cn",))


class NewsPipelineTests(unittest.TestCase):
    def test_translation_is_honest_when_backend_missing(self):
        raw = {
            "source_id": "official-cn", "external_id": "n1",
            "url": "https://www.gov.cn/story/1", "title": "Rate cut announced",
            "summary": "monetary policy", "language": "en",
            "published_at": NOW - timedelta(minutes=5),
        }
        article = normalize_article(raw, ingested_at=NOW)
        self.assertEqual(article.translation_status, "blocked_no_backend")
        self.assertIsNone(article.translated_title)
        with self.assertRaises(PermissionError):
            UnavailableTranslator().translate("hello", source_language="en", target_language="zh-CN")

    def test_future_publication_and_missing_timezone_are_rejected(self):
        raw = {
            "source_id": "official-cn", "external_id": "n1",
            "url": "https://www.gov.cn/story/1", "title": "Policy",
            "summary": "", "language": "zh-CN",
            "published_at": NOW + timedelta(minutes=1),
        }
        with self.assertRaisesRegex(ValueError, "未来新闻"):
            normalize_article(raw, ingested_at=NOW)
        raw["published_at"] = datetime(2026, 12, 21, 11, 0)
        with self.assertRaisesRegex(ValueError, "时区"):
            normalize_article(raw, ingested_at=NOW)

    def test_supply_chain_mapping_requires_licensed_reference_data(self):
        with self.assertRaisesRegex(ValueError, "blocked_on_data"):
            map_a_share_impacts(
                "battery supply chain shortage",
                aliases={"600000.SH": ("battery",)},
            )
        mapped = map_a_share_impacts(
            "新能源补贴支持电池产业",
            aliases={"600000.SH": ("电池产业",), "000001.SZ": ("银行",)},
            industry_map={"600000.SH": "battery", "300750.SZ": "battery"},
            etf_map={"510300.SH": ("600000.SH",)},
            supply_chain={"600000.SH": ("000001.SZ",)},
        )
        roles = {(item.instrument, item.role) for item in mapped}
        self.assertIn(("600000.SH", "direct"), roles)
        self.assertIn(("300750.SZ", "industry_peer"), roles)
        self.assertIn(("510300.SH", "etf"), roles)
        self.assertIn(("000001.SZ", "supply_chain"), roles)

    def test_replay_hides_events_until_ingestion_and_news_cannot_short_or_trade(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = GlobalNewsEventRegistry(Path(tmp) / "news.sqlite")
            registry.register_source(
                source_id="official-cn", domain="gov.cn", region="CN",
                trust_tier="OFFICIAL", license_policy="public-notice-metadata",
                enabled=True, registered_at=NOW,
            )
            raw = {
                "source_id": "official-cn", "external_id": "n1",
                "url": "https://www.gov.cn/story/1", "title": "央行降息",
                "summary": "货币政策降息", "language": "zh-CN",
                "published_at": NOW - timedelta(minutes=10),
            }
            article = normalize_article(raw, ingested_at=NOW - timedelta(minutes=4))
            stored = ingest_normalized_article(registry, article)
            event = analyze_and_record_event(
                registry, article=stored, summary=article.summary,
                aliases={"600000": ("降息",)}, source_trust="OFFICIAL",
                is_official=True, analyzed_at=NOW,
            )
            self.assertFalse(event.executable)
            early = replay_news_research(
                registry, bars_up(), decision_times=(NOW - timedelta(minutes=5),),
            )
            self.assertEqual(early, ())
            later = replay_news_research(registry, bars_up(), decision_times=(NOW,))
            self.assertEqual(len(later), 1)
            leaked = NewsResearchSignal(
                "x", NOW, ("600000",), 1, 0.9, "OFFICIAL", True, 4, True, False,
            )
            with self.assertRaises(PermissionError):
                news_long_only_orders(bars_up(), (leaked,))
            orders = news_long_only_orders(bars_up(), later)
            self.assertTrue(all(order.side in {Side.BUY, Side.SELL} for order in orders))
            self.assertFalse(any(order.side == Side.SELL and order.code not in {"600000"} for order in orders))

    def test_synthetic_news_predictions_are_labeled_and_research_stays_paper_only(self):
        bars = bars_up()
        signal = NewsResearchSignal(
            "evt-1", bars[0].timestamp, ("600000",), 1, 0.9, "OFFICIAL", True, 4,
        )
        report = evaluate_news_predictions(bars, (signal,), synthetic_fixture=True)
        self.assertTrue(report.synthetic_fixture)
        self.assertTrue(any("合成夹具" in note for note in report.notes))
        self.assertIsNotNone(report.next_day_hit_rate)
        self.assertIsNotNone(report.forward_3d_hit_rate)
        self.assertIsNotNone(report.forward_5d_hit_rate)
        result = run_autonomous_research(
            bars, FeeSchedule(0, 0, 0, 0), families=("trend_momentum",), max_experiments=2,
        )
        self.assertFalse(result.live_permission)
        self.assertTrue(any("新闻事件" in note for note in result.notes))
        runtime = UnifiedRiskRuntime(
            ROOT / "config" / "risk.paper.json", stage=AuthorizationStage.PAPER,
        )
        sized = runtime.size_research_or_paper(
            cash=100000, equity=100000, price=10, stop_distance_pct=0.05,
            fees=FeeSchedule(0.0003, 5, 0.0005, 0.00001),
            benchmark_label="neutral", volatility20=0.01,
        )
        self.assertFalse(sized.live_permission)
        with tempfile.TemporaryDirectory() as tmp:
            evo = StrategyEvolutionRegistry(Path(tmp) / "evo.sqlite")
            evo.register("news-alpha", "1.0.0", {"horizon": 4}, NOW)
            with self.assertRaises(PermissionError):
                evo.grant_live("news-alpha", "1.0.0")

    def test_paired_ablation_uses_same_path_and_never_claims_synthetic_predictive_value(self):
        bars = []
        start = datetime(2026, 11, 1, 15, tzinfo=UTC)
        for index in range(40):
            stamp = start + timedelta(days=index)
            bars.append(HistoricalBar("600000", stamp, 10 + index * 0.15, 10 + index * 0.15, "fixture"))
            bars.append(HistoricalBar("000001", stamp, 12 + ((-1) ** index) * 0.2, 12 + ((-1) ** index) * 0.2, "fixture"))
        signal = NewsResearchSignal(
            "evt-ablation", bars[4].timestamp, ("600000",), 1, 0.9, "OFFICIAL", True, 4,
        )
        runtime = UnifiedRiskRuntime(
            ROOT / "config" / "risk.paper.json", stage=AuthorizationStage.PAPER,
        )
        report = run_news_ablation(
            bars, FeeSchedule(0.0003, 5, 0.0005, 0.00001, slippage_bps=5),
            (signal,), baseline_family="trend_momentum", risk_runtime=runtime,
            licensed_historical_news=False, synthetic_fixture=True,
        )
        self.assertEqual(report.baseline.execution_model, report.with_news.execution_model)
        self.assertEqual(report.real_world_validation, "blocked_on_data")
        self.assertTrue(report.synthetic_fixture)
        self.assertFalse(report.predictive_value_claimed)
        self.assertFalse(report.significant_after_correction)
        self.assertIn("daily_return_difference", report.adjusted_p_values)
        self.assertGreaterEqual(len(report.adjusted_p_values), 7)
        self.assertTrue(any("合成对照" in note for note in report.notes))
        self.assertIsNotNone(report.baseline.next_day_accuracy)
        self.assertIsNotNone(report.with_news.forward_3d_mean_return)
        self.assertIsNotNone(report.with_news.forward_5d_mean_return)
        leaked = NewsResearchSignal(
            "future", bars[-1].timestamp + timedelta(days=3), ("600000",), 1, 0.9, "OFFICIAL", True, 4,
        )
        with self.assertRaisesRegex(ValueError, "前视泄漏"):
            run_news_ablation(bars, FeeSchedule(0, 0, 0, 0), (leaked,))

    def test_ablation_arms_use_independent_risk_runtimes(self):
        runtime = UnifiedRiskRuntime(
            ROOT / "config" / "risk.paper.json", stage=AuthorizationStage.PAPER,
        )
        first = runtime.clone()
        second = runtime.clone()
        self.assertIsNot(first, second)
        self.assertEqual(first.policy.content_sha256, second.policy.content_sha256)
        self.assertEqual(first.stage, second.stage)
        first.policy = None
        self.assertIsNotNone(second.policy)
        self.assertIsNotNone(runtime.policy)
        bars = []
        start = datetime(2026, 11, 1, 15, tzinfo=UTC)
        for index in range(40):
            stamp = start + timedelta(days=index)
            bars.append(HistoricalBar("600000", stamp, 10 + index * 0.15, 10 + index * 0.15, "fixture"))
            bars.append(HistoricalBar("000001", stamp, 12.0, 12.0, "fixture"))
        report = run_news_ablation(
            bars, FeeSchedule(0, 0, 0, 0), (), risk_runtime=runtime,
        )
        self.assertEqual(report.baseline.execution_model, report.with_news.execution_model)
        self.assertIsNotNone(runtime.policy)

    def test_negative_news_trims_baseline_long_without_shorting_and_respects_t_plus_one(self):
        start = datetime(2026, 12, 1, 15, tzinfo=UTC)
        bars = [
            HistoricalBar("600000", start + timedelta(days=index), 10 + index * 0.1, 10 + index * 0.1, "fixture")
            for index in range(8)
        ]
        baseline = (
            BacktestOrder("base-buy", "600000", Side.BUY, 200, bars[0].timestamp, "trend"),
        )
        same_day_negative = NewsResearchSignal(
            "neg-same", bars[0].timestamp, ("600000",), -1, 0.9, "OFFICIAL", True, 3,
        )
        later_negative = NewsResearchSignal(
            "neg-later", bars[2].timestamp, ("600000",), -1, 0.9, "OFFICIAL", True, 3,
        )
        blocked = news_long_only_orders(bars, (same_day_negative,), baseline_orders=baseline)
        self.assertFalse(any(order.side == Side.SELL for order in blocked))
        trimmed = news_long_only_orders(bars, (later_negative,), baseline_orders=baseline)
        sells = [order for order in trimmed if order.side == Side.SELL]
        self.assertEqual(len(sells), 1)
        self.assertEqual(sells[0].quantity, 100)
        self.assertLessEqual(sells[0].quantity, 200)
        self.assertFalse(any(order.quantity > 200 for order in sells))

    def test_false_positive_rate_uses_confusion_matrix_and_is_unavailable_without_negatives(self):
        from qiyun.news_pipeline import confusion_false_positive_rate, forward_close_return
        rate, reason = confusion_false_positive_rate(false_positives=2, true_negatives=6)
        self.assertAlmostEqual(rate, 0.25)
        self.assertIsNone(reason)
        missing, missing_reason = confusion_false_positive_rate(false_positives=0, true_negatives=0)
        self.assertIsNone(missing)
        self.assertEqual(missing_reason, "no_negative_observations")
        start = datetime(2026, 12, 1, 15, tzinfo=UTC)
        bars = [
            HistoricalBar("600000", start + timedelta(days=index), 10 + index, 10 + index, "fixture")
            for index in range(8)
        ]
        self.assertAlmostEqual(forward_close_return(bars, "600000", bars[0].timestamp, 3), 13 / 10 - 1)
        self.assertAlmostEqual(forward_close_return(bars, "600000", bars[0].timestamp, 5), 15 / 10 - 1)
        signal = NewsResearchSignal("h", bars[0].timestamp, ("600000",), 1, 0.9, "OFFICIAL", True, 3)
        pred = evaluate_news_predictions(bars, (signal,), synthetic_fixture=True)
        self.assertIsNotNone(pred.forward_3d_hit_rate)
        self.assertIsNotNone(pred.forward_5d_hit_rate)
        self.assertTrue(any("close[t+N]" in note for note in pred.notes))

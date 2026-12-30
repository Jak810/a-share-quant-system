"""Event-driven news research pipeline integrated with the existing registry.

News can create research hypotheses and long-only paper signals. It never
authorizes trades, never opens shorts, and never treats sentiment as a
guaranteed price forecast.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Mapping, Protocol, Sequence

from math import comb

from .backtest import BacktestOrder, EventBacktester, FeeSchedule, HistoricalBar
from .ledger import Side
from .multiple_testing import adjust_p_values
from .news_adapters import ADAPTERS, collect_from_adapter
from .news_event_registry import GlobalNewsEventRegistry, NewsEvent
from .news_intelligence import analyze_news
from .strategy_families import classify_regime, generate_family_orders
from .unified_risk_runtime import UnifiedRiskRuntime


LIVE_PERMISSION = False


class Translator(Protocol):
    def translate(self, text: str, *, source_language: str, target_language: str) -> str:
        ...


class UnavailableTranslator:
    def translate(self, text: str, *, source_language: str, target_language: str) -> str:
        if source_language == target_language:
            return text
        raise PermissionError("没有已许可的翻译后端，禁止伪造译文")


@dataclass(frozen=True)
class NormalizedArticle:
    source_id: str
    external_id: str
    url: str
    title: str
    summary: str
    language: str
    published_at: datetime
    ingested_at: datetime
    revised_at: datetime | None
    original_title: str
    translated_title: str | None
    content_sha256: str
    translation_status: str


@dataclass(frozen=True)
class MappedImpact:
    instrument: str
    role: str
    industry: str | None
    indirect: bool
    conflict: bool


@dataclass(frozen=True)
class NewsResearchSignal:
    event_id: str
    as_of: datetime
    instruments: tuple[str, ...]
    direction: int
    confidence: float
    credibility: str
    confirmed: bool
    expected_horizon_days: int
    executable: bool = False
    live_permission: bool = False


@dataclass(frozen=True)
class NewsPredictionReport:
    sample_count: int
    next_day_hit_rate: float | None
    horizon_3_to_5_hit_rate: float | None
    baseline_next_day_hit_rate: float | None
    improved_next_day: bool | None
    synthetic_fixture: bool
    notes: tuple[str, ...]


def adapter_availability_report() -> tuple[dict, ...]:
    return tuple({
        "adapter_id": item.adapter_id,
        "category": item.category,
        "availability": item.availability,
        "license_policy": item.license_policy,
        "notes": item.notes,
    } for item in ADAPTERS)


def normalize_article(
    raw: Mapping, *, ingested_at: datetime, translator: Translator | None = None,
    target_language: str = "zh-CN",
) -> NormalizedArticle:
    if ingested_at.tzinfo is None:
        raise ValueError("采集时间必须带时区")
    published = raw["published_at"]
    if not isinstance(published, datetime) or published.tzinfo is None:
        raise ValueError("发布时间必须带时区")
    if published.astimezone(timezone.utc) > ingested_at.astimezone(timezone.utc) + timedelta(seconds=5):
        raise ValueError("发布时间晚于采集时间，拒绝未来新闻")
    title = str(raw["title"]).strip()
    summary = str(raw.get("summary") or "")
    language = str(raw.get("language") or "und")
    translated = None
    translation_status = "not_required" if language in {target_language, "und"} else "blocked_no_backend"
    backend = translator or UnavailableTranslator()
    if language not in {target_language, "und"}:
        try:
            translated = backend.translate(title, source_language=language, target_language=target_language)
            translation_status = "translated"
        except PermissionError:
            translated = None
            translation_status = "blocked_no_backend"
    digest = sha256(f"{title}\n{summary}".encode("utf-8")).hexdigest()
    revised = raw.get("revised_at")
    return NormalizedArticle(
        source_id=str(raw["source_id"]), external_id=str(raw["external_id"]),
        url=str(raw["url"]), title=title, summary=summary, language=language,
        published_at=published, ingested_at=ingested_at, revised_at=revised,
        original_title=title, translated_title=translated, content_sha256=digest,
        translation_status=translation_status,
    )


def map_a_share_impacts(
    text: str,
    *,
    aliases: Mapping[str, Sequence[str]],
    industry_map: Mapping[str, str] | None = None,
    supply_chain: Mapping[str, Sequence[str]] | None = None,
    etf_map: Mapping[str, Sequence[str]] | None = None,
) -> tuple[MappedImpact, ...]:
    folded = text.casefold()
    hits = []
    for instrument, names in aliases.items():
        if any(str(alias).casefold() in folded for alias in names):
            hits.append(instrument.upper())
    impacts: list[MappedImpact] = []
    industries = set()
    for instrument in hits:
        industry = None if industry_map is None else industry_map.get(instrument)
        if industry:
            industries.add(industry)
        impacts.append(MappedImpact(instrument, "direct", industry, False, False))
    if industry_map:
        for instrument, industry in industry_map.items():
            if industry in industries and instrument.upper() not in hits:
                impacts.append(MappedImpact(instrument.upper(), "industry_peer", industry, True, False))
    if etf_map:
        for etf, members in etf_map.items():
            if any(member.upper() in hits for member in members):
                impacts.append(MappedImpact(etf.upper(), "etf", None, True, False))
    if supply_chain is None:
        if any(token in folded for token in ("supply chain", "供应链", "断供")):
            raise ValueError("供应链映射需要持牌参考数据，当前标记为blocked_on_data")
    else:
        for instrument in hits:
            for related in supply_chain.get(instrument, ()):
                impacts.append(MappedImpact(related.upper(), "supply_chain", None, True, False))
    directions = {}
    for item in impacts:
        directions.setdefault(item.instrument, set()).add(item.role)
    resolved = []
    for item in impacts:
        conflict = len(directions[item.instrument]) > 1
        resolved.append(MappedImpact(item.instrument, item.role, item.industry, item.indirect, conflict))
    return tuple(resolved)


def ingest_normalized_article(registry: GlobalNewsEventRegistry, article: NormalizedArticle):
    return registry.ingest_article(
        source_id=article.source_id, external_id=article.external_id, url=article.url,
        title=article.original_title, language=article.language,
        published_at=article.published_at, retrieved_at=article.ingested_at,
        content_sha256=article.content_sha256,
    )


def analyze_and_record_event(
    registry: GlobalNewsEventRegistry,
    *,
    article,
    summary: str,
    aliases: Mapping[str, Sequence[str]],
    source_trust: str,
    is_official: bool,
    analyzed_at: datetime,
    prior_hashes: Sequence[str] = (),
) -> NewsEvent:
    analysis = analyze_news(
        title=article.title, summary=summary, aliases=aliases,
        source_trust=source_trust, is_official=is_official, prior_story_hashes=prior_hashes,
    )
    return registry.record_event(
        event_id=f"evt-{article.article_id[:16]}",
        event_type=analysis.event_type, direction=analysis.direction,
        impact_strength=analysis.impact_strength, confidence=analysis.confidence,
        novelty=analysis.novelty, uncertainty=analysis.uncertainty,
        a_share_relevance=analysis.a_share_relevance,
        evidence_article_ids=(article.article_id,),
        affected_instruments=analysis.affected_instruments,
        analyst_id="news-pipeline", analyzed_at=analyzed_at,
    )


def events_available_at(registry: GlobalNewsEventRegistry, decision_time: datetime) -> tuple[NewsEvent, ...]:
    return registry.events_as_of(decision_time)


def news_long_only_orders(
    bars: Sequence[HistoricalBar],
    signals: Sequence[NewsResearchSignal],
    *,
    quantity: int = 100,
) -> tuple[BacktestOrder, ...]:
    """Positive confirmed news may open a long; negative news may only exit a long."""
    if LIVE_PERMISSION:
        raise RuntimeError("live permission constant corrupted")
    by_code: dict[str, list[HistoricalBar]] = {}
    for bar in bars:
        by_code.setdefault(bar.code, []).append(bar)
    orders: list[BacktestOrder] = []
    held: set[str] = set()
    for signal in sorted(signals, key=lambda item: item.as_of):
        if signal.executable or signal.live_permission:
            raise PermissionError("新闻信号不得携带交易或实盘权限")
        if not signal.confirmed or signal.confidence < 0.5:
            continue
        for code in signal.instruments:
            history = [bar for bar in by_code.get(code, ()) if bar.timestamp >= signal.as_of]
            if not history:
                continue
            stamp = history[0].timestamp
            if signal.direction > 0 and code not in held:
                orders.append(BacktestOrder(
                    f"news-{signal.event_id}-{code}-buy", code, Side.BUY, quantity, stamp, "news_event",
                ))
                held.add(code)
            elif signal.direction < 0 and code in held:
                orders.append(BacktestOrder(
                    f"news-{signal.event_id}-{code}-sell", code, Side.SELL, quantity, stamp, "news_event",
                ))
                held.remove(code)
    return tuple(orders)


def _forward_return(bars: Sequence[HistoricalBar], code: str, start: datetime, horizon: int) -> float | None:
    series = [bar for bar in bars if bar.code == code and bar.timestamp >= start]
    if len(series) <= horizon:
        return None
    return series[horizon].close / series[0].close - 1.0


def evaluate_news_predictions(
    bars: Sequence[HistoricalBar],
    signals: Sequence[NewsResearchSignal],
    *,
    synthetic_fixture: bool = True,
) -> NewsPredictionReport:
    next_hits = next_total = 0
    horizon_hits = horizon_total = 0
    baseline_hits = baseline_total = 0
    codes = sorted({bar.code for bar in bars})
    for signal in signals:
        if signal.direction == 0 or not signal.instruments:
            continue
        for code in signal.instruments:
            nxt = _forward_return(bars, code, signal.as_of, 1)
            later = _forward_return(bars, code, signal.as_of, 4)
            if nxt is not None:
                next_total += 1
                if (signal.direction > 0 and nxt > 0) or (signal.direction < 0 and nxt < 0):
                    next_hits += 1
            if later is not None:
                horizon_total += 1
                if (signal.direction > 0 and later > 0) or (signal.direction < 0 and later < 0):
                    horizon_hits += 1
    for code in codes:
        series = [bar for bar in bars if bar.code == code]
        for index in range(len(series) - 1):
            baseline_total += 1
            if series[index + 1].close > series[index].close:
                baseline_hits += 1
    next_rate = None if next_total == 0 else next_hits / next_total
    horizon_rate = None if horizon_total == 0 else horizon_hits / horizon_total
    baseline_rate = None if baseline_total == 0 else baseline_hits / baseline_total
    improved = None if next_rate is None or baseline_rate is None else next_rate > baseline_rate
    notes = [
        "情绪分数不是价格预测保证。",
        "新闻信号只用于研究评估，不授权交易。",
    ]
    if synthetic_fixture:
        notes.append("本评估使用合成夹具，不是真实新闻或真实行情验收。")
    return NewsPredictionReport(
        next_total, next_rate, horizon_rate, baseline_rate, improved, synthetic_fixture, tuple(notes),
    )


def replay_news_research(
    registry: GlobalNewsEventRegistry,
    bars: Sequence[HistoricalBar],
    *,
    decision_times: Sequence[datetime],
) -> tuple[NewsResearchSignal, ...]:
    signals = []
    for decision in decision_times:
        for event in events_available_at(registry, decision):
            confirmed = event.uncertainty < 0.6 and event.confidence >= 0.5
            signals.append(NewsResearchSignal(
                event.event_id, decision, event.affected_instruments, event.direction,
                event.confidence, "registry", confirmed, 4, False, False,
            ))
    return tuple(signals)


def news_regime_reliability(
    bars: Sequence[HistoricalBar], signals: Sequence[NewsResearchSignal],
) -> dict[str, float | None]:
    grouped: dict[str, list[NewsResearchSignal]] = {}
    for signal in signals:
        window = [bar for bar in bars if bar.timestamp <= signal.as_of]
        if len({bar.timestamp for bar in window}) < 11:
            continue
        regime = classify_regime(window, lookback=10)
        grouped.setdefault(regime, []).append(signal)
    out: dict[str, float | None] = {}
    for regime, items in grouped.items():
        report = evaluate_news_predictions(bars, items, synthetic_fixture=True)
        out[regime] = report.next_day_hit_rate
    return out


def collect_configured_feed(adapter_id: str, **kwargs) -> tuple[dict, ...]:
    return collect_from_adapter(adapter_id, **kwargs)


@dataclass(frozen=True)
class AblationArmMetrics:
    net_return: float
    sharpe: float | None
    max_drawdown: float
    volatility: float
    trade_count: int
    total_fees: float
    total_slippage: float
    next_day_accuracy: float | None
    next_day_mean_return: float | None
    forward_3d_mean_return: float | None
    forward_5d_mean_return: float | None
    precision: float | None
    false_positive_rate: float | None
    execution_model: str


@dataclass(frozen=True)
class NewsAblationReport:
    baseline_family: str
    baseline: AblationArmMetrics
    with_news: AblationArmMetrics
    incremental: dict[str, float | None]
    raw_p_values: dict[str, float]
    adjusted_p_values: dict[str, float]
    significant_after_correction: bool
    real_world_validation: str
    synthetic_fixture: bool
    predictive_value_claimed: bool
    notes: tuple[str, ...]


def _equity_returns(report) -> list[float]:
    equity = [value for _stamp, value in report.equity_curve]
    return [equity[i] / equity[i - 1] - 1.0 for i in range(1, len(equity))]


def _sharpe(returns: Sequence[float]) -> float | None:
    if len(returns) < 2:
        return None
    mean = sum(returns) / len(returns)
    var = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    if var <= 0:
        return None
    return mean / (var ** 0.5) * (252 ** 0.5)


def _vol(returns: Sequence[float]) -> float:
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    var = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    return var ** 0.5


def _sign_test_pvalue(differences: Sequence[float]) -> float:
    positive = sum(1 for value in differences if value > 0)
    negative = sum(1 for value in differences if value < 0)
    n = positive + negative
    if n == 0:
        return 1.0
    k = min(positive, negative)
    tail = sum(comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def _forward_from_bars(bars: Sequence[HistoricalBar], code: str, stamp: datetime, horizon: int) -> float | None:
    series = [bar for bar in bars if bar.code == code and bar.timestamp >= stamp]
    if len(series) <= horizon:
        return None
    return series[horizon].close / series[0].close - 1.0


def _arm_metrics(report, bars: Sequence[HistoricalBar]) -> AblationArmMetrics:
    returns = _equity_returns(report)
    buys = [trade for trade in report.trades if trade.side == Side.BUY]
    next_hits = next_total = 0
    fwd3, fwd5 = [], []
    profitable = 0
    for trade in buys:
        nxt = _forward_from_bars(bars, trade.code, trade.executed_at, 1)
        day3 = _forward_from_bars(bars, trade.code, trade.executed_at, 3)
        day5 = _forward_from_bars(bars, trade.code, trade.executed_at, 5)
        if nxt is not None:
            next_total += 1
            if nxt > 0:
                next_hits += 1
                profitable += 1
        if day3 is not None:
            fwd3.append(day3)
        if day5 is not None:
            fwd5.append(day5)
    precision = None if not buys or next_total == 0 else profitable / next_total
    fpr = None if precision is None else 1.0 - precision
    return AblationArmMetrics(
        report.net_return, _sharpe(returns), report.max_drawdown, _vol(returns),
        report.trade_count, report.total_fees, report.total_slippage_cost,
        None if next_total == 0 else next_hits / next_total,
        None if next_total == 0 else sum(
            _forward_from_bars(bars, trade.code, trade.executed_at, 1) or 0.0 for trade in buys
        ) / max(next_total, 1),
        None if not fwd3 else sum(fwd3) / len(fwd3),
        None if not fwd5 else sum(fwd5) / len(fwd5),
        precision, fpr, report.execution_model,
    )


def _apply_risk_quantity(orders: Sequence[BacktestOrder], bars: Sequence[HistoricalBar],
                         fees: FeeSchedule, risk_runtime: UnifiedRiskRuntime | None) -> tuple[BacktestOrder, ...]:
    if risk_runtime is None:
        return tuple(orders)
    prices = {(bar.code, bar.timestamp): bar.close for bar in bars}
    resized = []
    for order in orders:
        price = prices.get((order.code, order.signal_at))
        if price is None:
            resized.append(order)
            continue
        decision = risk_runtime.size_research_or_paper(
            cash=100000, equity=100000, price=price, stop_distance_pct=0.05,
            fees=fees, benchmark_label="neutral", volatility20=0.01,
        )
        quantity = decision.shares if decision.shares >= 100 else 0
        if quantity <= 0:
            continue
        resized.append(BacktestOrder(
            order.order_id, order.code, order.side, quantity, order.signal_at, order.source,
        ))
    return tuple(resized)


def run_news_ablation(
    bars: Sequence[HistoricalBar],
    fees: FeeSchedule,
    signals: Sequence[NewsResearchSignal],
    *,
    baseline_family: str = "trend_momentum",
    risk_runtime: UnifiedRiskRuntime | None = None,
    licensed_historical_news: bool = False,
    synthetic_fixture: bool = True,
) -> NewsAblationReport:
    """Paired comparison of one baseline family with and without news overlay."""
    if LIVE_PERMISSION:
        raise RuntimeError("live permission constant corrupted")
    last_bar = max(bar.timestamp for bar in bars)
    for signal in signals:
        if signal.as_of > last_bar:
            raise ValueError("新闻信号晚于样本末期，存在前视泄漏")
        if signal.executable or signal.live_permission:
            raise PermissionError("新闻信号不得携带交易或实盘权限")
    baseline_orders = generate_family_orders(baseline_family, bars)
    news_orders = news_long_only_orders(bars, signals)
    combined = tuple(baseline_orders) + tuple(news_orders)
    baseline_orders = _apply_risk_quantity(baseline_orders, bars, fees, risk_runtime)
    combined = _apply_risk_quantity(combined, bars, fees, risk_runtime)
    baseline_report = EventBacktester(100000, fees).run(bars, baseline_orders)
    news_report = EventBacktester(100000, fees).run(bars, combined)
    baseline = _arm_metrics(baseline_report, bars)
    with_news = _arm_metrics(news_report, bars)
    base_rets = _equity_returns(baseline_report)
    news_rets = _equity_returns(news_report)
    n = min(len(base_rets), len(news_rets))
    diffs = [news_rets[i] - base_rets[i] for i in range(n)]
    incremental = {
        "net_return": with_news.net_return - baseline.net_return,
        "sharpe": None if with_news.sharpe is None or baseline.sharpe is None else with_news.sharpe - baseline.sharpe,
        "max_drawdown": with_news.max_drawdown - baseline.max_drawdown,
        "volatility": with_news.volatility - baseline.volatility,
        "next_day_accuracy": None if with_news.next_day_accuracy is None or baseline.next_day_accuracy is None
        else with_news.next_day_accuracy - baseline.next_day_accuracy,
        "next_day_mean_return": None if with_news.next_day_mean_return is None or baseline.next_day_mean_return is None
        else with_news.next_day_mean_return - baseline.next_day_mean_return,
        "forward_3d_mean_return": None if with_news.forward_3d_mean_return is None or baseline.forward_3d_mean_return is None
        else with_news.forward_3d_mean_return - baseline.forward_3d_mean_return,
        "forward_5d_mean_return": None if with_news.forward_5d_mean_return is None or baseline.forward_5d_mean_return is None
        else with_news.forward_5d_mean_return - baseline.forward_5d_mean_return,
        "precision": None if with_news.precision is None or baseline.precision is None
        else with_news.precision - baseline.precision,
        "false_positive_rate": None if with_news.false_positive_rate is None or baseline.false_positive_rate is None
        else with_news.false_positive_rate - baseline.false_positive_rate,
        "trade_count": float(with_news.trade_count - baseline.trade_count),
        "total_costs": (with_news.total_fees + with_news.total_slippage) - (baseline.total_fees + baseline.total_slippage),
    }
    raw = {
        "daily_return_difference": _sign_test_pvalue(diffs),
        "next_day_accuracy": 1.0,
        "forward_3d": 1.0,
        "forward_5d": 1.0,
        "sharpe": 1.0,
        "drawdown": 1.0,
        "precision": 1.0,
        "false_positive_rate": 1.0,
        "trade_frequency": 1.0,
    }
    corrected = adjust_p_values(raw, method="bonferroni", alpha=0.05)
    adjusted = {row.hypothesis: row.adjusted_p_value for row in corrected.hypotheses}
    significant = any(row.significant for row in corrected.hypotheses) and not synthetic_fixture and licensed_historical_news
    notes = [
        "对照实验使用同一数据、宇宙、费用、执行模型和风险路径。",
        "新闻叠加保持只做多：正向新闻可开多，负向新闻只能平掉已有多头。",
        "情绪或分类准确率不能单独证明增量价值。",
    ]
    real_world = "evaluated" if licensed_historical_news and not synthetic_fixture else "blocked_on_data"
    if synthetic_fixture:
        notes.append("合成对照只用于工程测试，不得作为预测价值或盈利证据。")
    if real_world == "blocked_on_data":
        notes.append("缺少持牌历史新闻，真实世界增量验证标记为blocked_on_data。")
    notes.append("除配对日收益符号检验外，单条路径上的其他指标差异不构成独立样本，p值记为1。")
    return NewsAblationReport(
        baseline_family, baseline, with_news, incremental, raw, adjusted, significant,
        real_world, synthetic_fixture, False, tuple(notes),
    )

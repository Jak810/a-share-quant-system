"""Candidate-grade backtest gates for data quality, look-ahead and survivorship.

Exploratory daily-bar runs may proceed with explicit simplified labels.
Candidate-grade acceptance fails closed unless point-in-time quality,
calendar, corporate-action and universe evidence are present. Synthetic
fixtures can exercise these gates; they are not real-data acceptance.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Sequence

from .data_quality import DatasetQualityEvidence
from .universe import SecurityAttributePeriod, SecurityMasterRecord


@dataclass(frozen=True)
class BacktestCredibilityReport:
    grade: str
    blockers: tuple[str, ...]
    notes: tuple[str, ...]

    @property
    def candidate_grade(self) -> bool:
        return self.grade == "CANDIDATE" and not self.blockers


def evaluate_backtest_credibility(
    *,
    quality: DatasetQualityEvidence | None,
    signal_times: Sequence[datetime],
    bar_times: Sequence[datetime],
    universe_as_of: date | None,
    security_master: Sequence[SecurityMasterRecord] | None,
    historical_attributes: Sequence[SecurityAttributePeriod] | None,
    includes_delisted: bool,
    corporate_actions_point_in_time: bool,
    execution_model: str,
    auction_evidence_present: bool,
    synthetic_fixture: bool,
) -> BacktestCredibilityReport:
    blockers: list[str] = []
    notes: list[str] = [
        "合成或本地夹具只能证明代码路径，不能替代真实历史数据验收。"
        if synthetic_fixture else
        "真实数据验收仍需供应商许可、点时主数据和独立核验。"
    ]
    if quality is None:
        blockers.append("DATA_QUALITY_EVIDENCE_MISSING")
    else:
        blockers.extend(quality.blockers)
    if any(stamp.tzinfo is None or stamp.utcoffset() is None for stamp in (*signal_times, *bar_times)):
        blockers.append("NAIVE_TIMESTAMP")
    if signal_times and bar_times:
        latest_bar = max(bar_times)
        if any(signal > latest_bar for signal in signal_times):
            blockers.append("LOOKAHEAD_SIGNAL_AFTER_LAST_BAR")
        ordered_bars = list(bar_times)
        if ordered_bars != sorted(ordered_bars):
            blockers.append("BAR_TIME_REGRESSION")
    if not corporate_actions_point_in_time:
        blockers.append("CORPORATE_ACTIONS_NOT_POINT_IN_TIME")
    if universe_as_of is None or security_master is None:
        blockers.append("UNIVERSE_ASOF_MISSING")
    else:
        if not includes_delisted:
            blockers.append("SURVIVORSHIP_BIAS_UNCONTROLLED")
        if historical_attributes is None:
            blockers.append("POINT_IN_TIME_ATTRIBUTES_MISSING")
        else:
            for record in security_master:
                covering = [
                    item for item in historical_attributes
                    if item.code == record.code
                    and item.effective_from <= universe_as_of
                    and (item.effective_to is None or universe_as_of < item.effective_to)
                ]
                if len(covering) != 1:
                    blockers.append(f"ATTRIBUTE_COVERAGE_INVALID:{record.code}")
                    break
                if covering[0].effective_from > universe_as_of:
                    blockers.append("FUTURE_ATTRIBUTE_LEAK")
                    break
    if execution_model == "call_auction_evidence" and not auction_evidence_present:
        blockers.append("AUCTION_EVIDENCE_MISSING")
    if execution_model == "simplified_daily_open":
        notes.append("当前执行为简化开盘价模型，不是集合竞价准确回测。")
    grade = "CANDIDATE" if not blockers else "EXPLORATORY_BLOCKED"
    return BacktestCredibilityReport(grade, tuple(blockers), tuple(notes))

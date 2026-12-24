"""Auditable point-in-time dataset quality evidence for quantitative research."""
from __future__ import annotations

from dataclasses import dataclass
import math
from numbers import Real


def _finite_ratio(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name}必须为有限实数")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name}必须为有限实数") from None
    if not math.isfinite(number):
        raise ValueError(f"{name}必须为有限实数")
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{name}必须在[0,1]")
    return number


def _count(value: object, name: str, *, positive: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < (1 if positive else 0):
        raise ValueError(f"{name}必须为{'正' if positive else '非负'}整数")
    return value


@dataclass(frozen=True)
class DatasetQualityEvidence:
    dataset_sha256: str
    observation_count: int
    duplicate_observation_count: int
    missing_observation_count: int
    invalid_price_volume_count: int
    timestamp_regression_count: int
    future_available_at_count: int
    security_coverage_ratio: float
    source_lineage_verified: bool
    corporate_actions_point_in_time: bool
    trading_calendar_verified: bool
    max_missing_ratio: float = 0.01
    min_security_coverage_ratio: float = 0.98
    expected_observation_count: int | None = None

    def __post_init__(self) -> None:
        if (not isinstance(self.dataset_sha256, str) or len(self.dataset_sha256) != 64
                or any(c not in "0123456789abcdef" for c in self.dataset_sha256)):
            raise ValueError("dataset_sha256必须为64位小写SHA-256")
        _count(self.observation_count, "observation_count", positive=True)
        if self.expected_observation_count is not None:
            _count(self.expected_observation_count, "expected_observation_count", positive=True)
            if self.expected_observation_count < self.observation_count:
                raise ValueError("expected_observation_count不得小于实际观测数")
        for name in ("duplicate_observation_count", "missing_observation_count",
                     "invalid_price_volume_count", "timestamp_regression_count",
                     "future_available_at_count"):
            _count(getattr(self, name), name)
        for name in ("duplicate_observation_count", "missing_observation_count",
                     "invalid_price_volume_count", "future_available_at_count"):
            limit = (self.expected_observation_count or self.observation_count) if name == "missing_observation_count" else self.observation_count
            if getattr(self, name) > limit:
                raise ValueError(f"{name}不得超过对应观测总数")
        if self.timestamp_regression_count >= self.observation_count:
            raise ValueError("timestamp_regression_count不得超过observation_count - 1")
        for name in ("security_coverage_ratio", "max_missing_ratio", "min_security_coverage_ratio"):
            _finite_ratio(getattr(self, name), name)
        for name in ("source_lineage_verified", "corporate_actions_point_in_time",
                     "trading_calendar_verified"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name}必须为bool")

    @property
    def missing_ratio(self) -> float:
        denominator = self.expected_observation_count or self.observation_count
        return self.missing_observation_count / denominator

    @property
    def blockers(self) -> tuple[str, ...]:
        failures = []
        if self.duplicate_observation_count: failures.append("DUPLICATE_OBSERVATIONS")
        if self.missing_ratio > self.max_missing_ratio: failures.append("MISSING_DATA_THRESHOLD")
        if self.invalid_price_volume_count: failures.append("INVALID_PRICE_VOLUME")
        if self.timestamp_regression_count: failures.append("TIMESTAMP_ORDER_INVALID")
        if self.future_available_at_count: failures.append("FUTURE_INFORMATION_LEAKAGE")
        if self.security_coverage_ratio < self.min_security_coverage_ratio:
            failures.append("SECURITY_COVERAGE_INSUFFICIENT")
        if not self.source_lineage_verified: failures.append("SOURCE_LINEAGE_UNVERIFIED")
        if not self.corporate_actions_point_in_time: failures.append("CORPORATE_ACTIONS_NOT_POINT_IN_TIME")
        if not self.trading_calendar_verified: failures.append("TRADING_CALENDAR_UNVERIFIED")
        return tuple(failures)

    @property
    def eligible(self) -> bool:
        return not self.blockers


def audit_market_bars(
    bars,
    *,
    expected_observations,
    source_lineage_verified: bool,
    corporate_actions_point_in_time: bool,
    trading_calendar_verified: bool,
    future_available_at_count: int,
    max_missing_ratio: float = 0.01,
    min_security_coverage_ratio: float = 0.98,
) -> DatasetQualityEvidence:
    """Build quality evidence from bars and an explicit expected trading panel.

    expected_observations must be derived from an independently verified
    exchange calendar and point-in-time security lifecycles. This function
    never infers sessions from weekdays or natural-day gaps.
    """
    import hashlib
    import json
    from datetime import date, datetime

    rows = tuple(bars)
    expected = tuple(expected_observations)
    if not rows:
        raise ValueError("行情快照不能为空")
    if not expected:
        raise ValueError("必须提供基于交易日历和证券生命周期的预期观测面板")
    expected_set = set()
    for item in expected:
        if (not isinstance(item, tuple) or len(item) != 2
                or not isinstance(item[0], str) or type(item[1]) is not date):
            raise ValueError("预期观测面板必须由(证券代码,date)组成")
        if item in expected_set:
            raise ValueError("预期观测面板不能重复")
        expected_set.add(item)

    seen = set()
    duplicates = 0
    regressions = 0
    previous = None
    invalid = 0
    codes = set()
    canonical_rows = []
    for bar in rows:
        key = (bar.code, bar.timestamp)
        if key in seen:
            duplicates += 1
        seen.add(key)
        order_key = (bar.timestamp, bar.code)
        if previous is not None and order_key < previous:
            regressions += 1
        previous = order_key
        codes.add(bar.code)
        nums = (bar.open, bar.high, bar.low, bar.close, bar.volume, bar.amount)
        if (any(isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(float(v)) for v in nums)
                or min(bar.open, bar.high, bar.low, bar.close) <= 0
                or bar.volume < 0 or bar.amount < 0
                or bar.high < max(bar.open, bar.close, bar.low)
                or bar.low > min(bar.open, bar.close, bar.high)):
            invalid += 1
        canonical_rows.append({
            "code": bar.code, "timestamp": bar.timestamp.isoformat(),
            "open": float(bar.open), "high": float(bar.high), "low": float(bar.low),
            "close": float(bar.close), "volume": float(bar.volume), "amount": float(bar.amount),
            "source": bar.source, "adjustment_basis": bar.adjustment_basis,
            "suspended": bar.suspended, "limit_up": bar.limit_up,
            "limit_down": bar.limit_down,
        })
    observed = {(bar.code, bar.timestamp.date()) for bar in rows}
    missing = len(expected_set - observed)
    # Unexpected rows are not silently treated as valid expected observations.
    unexpected = len(observed - expected_set)
    if unexpected:
        invalid += unexpected
    digest = hashlib.sha256(json.dumps(
        canonical_rows, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")).hexdigest()
    coverage = len(codes & {code for code, _ in expected_set}) / len(
        {code for code, _ in expected_set}
    )
    return DatasetQualityEvidence(
        dataset_sha256=digest, observation_count=len(rows),
        duplicate_observation_count=duplicates,
        missing_observation_count=missing,
        invalid_price_volume_count=invalid,
        timestamp_regression_count=regressions,
        future_available_at_count=future_available_at_count,
        security_coverage_ratio=coverage,
        source_lineage_verified=source_lineage_verified,
        corporate_actions_point_in_time=corporate_actions_point_in_time,
        trading_calendar_verified=trading_calendar_verified,
        max_missing_ratio=max_missing_ratio,
        min_security_coverage_ratio=min_security_coverage_ratio,
        expected_observation_count=len(expected_set),
    )

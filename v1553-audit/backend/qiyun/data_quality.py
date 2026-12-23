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

    def __post_init__(self) -> None:
        if (not isinstance(self.dataset_sha256, str) or len(self.dataset_sha256) != 64
                or any(c not in "0123456789abcdef" for c in self.dataset_sha256)):
            raise ValueError("dataset_sha256必须为64位小写SHA-256")
        _count(self.observation_count, "observation_count", positive=True)
        for name in ("duplicate_observation_count", "missing_observation_count",
                     "invalid_price_volume_count", "timestamp_regression_count",
                     "future_available_at_count"):
            _count(getattr(self, name), name)
        for name in ("duplicate_observation_count", "missing_observation_count",
                     "invalid_price_volume_count", "future_available_at_count"):
            if getattr(self, name) > self.observation_count:
                raise ValueError(f"{name}不得超过observation_count")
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
        return self.missing_observation_count / self.observation_count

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

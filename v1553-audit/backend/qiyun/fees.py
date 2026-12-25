"""Effective-dated explicit fee schedules for research backtests."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from math import isfinite
from pathlib import Path
from typing import Iterable

from .backtest import FeeSchedule


@dataclass(frozen=True)
class _DatedFeeSchedule:
    effective_from: date
    effective_to: date | None
    fees: FeeSchedule


@dataclass(frozen=True)
class FeeScheduleBook:
    """Date-indexed fee schedule; gaps and overlaps are rejected."""

    schedules: tuple[_DatedFeeSchedule, ...]

    @classmethod
    def from_json(cls, path: str | Path) -> "FeeScheduleBook":
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("费用配置文件无法读取或不是有效JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("schedules"), list):
            raise ValueError("费用配置必须包含schedules数组")
        if not payload["schedules"]:
            raise ValueError("费用配置schedules不得为空")
        required = (
            "effective_from", "effective_to", "commission_rate",
            "minimum_commission_cny", "stamp_duty_sell_rate",
            "transfer_fee_rate", "slippage_bps",
        )
        dated: list[_DatedFeeSchedule] = []
        for index, item in enumerate(payload["schedules"]):
            if not isinstance(item, dict):
                raise ValueError(f"费用配置第{index + 1}项必须是对象")
            missing = [field for field in required if field not in item]
            if missing:
                raise ValueError("费用配置缺少必填字段: " + ", ".join(missing))
            try:
                start = date.fromisoformat(item["effective_from"])
                end = (date.fromisoformat(item["effective_to"])
                       if item["effective_to"] is not None else None)
            except (TypeError, ValueError):
                raise ValueError("费用生效日期必须使用YYYY-MM-DD") from None
            if end is not None and end < start:
                raise ValueError("费用生效日期范围无效")
            fields = {
                "commission_rate": "commission_rate",
                "minimum_commission": "minimum_commission_cny",
                "sell_tax_rate": "stamp_duty_sell_rate",
                "transfer_rate": "transfer_fee_rate",
                "slippage_bps": "slippage_bps",
            }
            values = {}
            try:
                for target, source in fields.items():
                    raw = item[source]
                    if isinstance(raw, bool):
                        raise ValueError
                    value = float(raw)
                    if not isfinite(value) or value < 0:
                        raise ValueError
                    values[target] = value
                schedule = FeeSchedule(**values)
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f"费用配置第{index + 1}项包含无效费率") from None
            dated.append(_DatedFeeSchedule(start, end, schedule))
        dated.sort(key=lambda row: row.effective_from)
        for previous, current in zip(dated, dated[1:]):
            if previous.effective_to is None or current.effective_from <= previous.effective_to:
                raise ValueError("fee schedule periods overlap")
        return cls(tuple(dated))

    def for_date(self, on_date: date) -> FeeSchedule:
        if type(on_date) is not date:
            raise ValueError("费用查询日期必须是date")
        matches = [
            item.fees for item in self.schedules
            if item.effective_from <= on_date
            and (item.effective_to is None or on_date <= item.effective_to)
        ]
        if len(matches) != 1:
            raise ValueError(f"日期{on_date.isoformat()}没有生效费率")
        return matches[0]

    def validate_dates(self, dates: Iterable[date]) -> None:
        for day in dates:
            self.for_date(day)

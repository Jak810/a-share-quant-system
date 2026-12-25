"""Strict point-in-time CSV resolver for historical A-share trading flags.

The file is an explicit data source, not a rule inference engine. Missing
security/session rows fail closed; no board/ST rule is guessed from a ticker.
"""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Mapping


_REQUIRED = {"code", "date", "suspended", "limit_up", "limit_down"}


def _parse_flag(value: str, field: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true"}:
        return True
    if normalized in {"0", "false"}:
        return False
    raise ValueError(f"{field}必须明确为true/false或1/0")


class HistoricalFlagsCsvResolver:
    """Callable (code, date) -> explicit suspension/limit flags."""

    def __init__(self, records: Mapping[tuple[str, date], Mapping[str, bool]]):
        if not isinstance(records, Mapping) or not records:
            raise ValueError("历史交易标记记录不能为空")
        normalized: dict[tuple[str, date], dict[str, bool]] = {}
        for key, flags in records.items():
            if (not isinstance(key, tuple) or len(key) != 2
                    or not isinstance(key[0], str) or not key[0]
                    or type(key[1]) is not date):
                raise ValueError("历史交易标记键必须为(code, date)")
            if set(flags) != {"suspended", "limit_up", "limit_down"}:
                raise ValueError("历史交易标记字段必须恰好包含suspended/limit_up/limit_down")
            if any(type(flags[name]) is not bool for name in flags):
                raise ValueError("历史交易标记值必须为bool")
            if flags["suspended"] and (flags["limit_up"] or flags["limit_down"]):
                raise ValueError("停牌日不能同时标记涨停或跌停")
            normalized[key] = dict(flags)
        self._records = normalized

    @classmethod
    def from_csv(cls, path: str | Path) -> "HistoricalFlagsCsvResolver":
        rows: dict[tuple[str, date], dict[str, bool]] = {}
        with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or set(reader.fieldnames) != _REQUIRED:
                raise ValueError("历史标记CSV表头必须恰好为code,date,suspended,limit_up,limit_down")
            for line, row in enumerate(reader, start=2):
                try:
                    code = row["code"].strip()
                    if not code or code != row["code"]:
                        raise ValueError("证券代码不能为空且不得含首尾空格")
                    day = date.fromisoformat(row["date"].strip())
                    key = (code, day)
                    if key in rows:
                        raise ValueError(f"重复历史交易标记: {code} {day}")
                    rows[key] = {
                        "suspended": _parse_flag(row["suspended"], "suspended"),
                        "limit_up": _parse_flag(row["limit_up"], "limit_up"),
                        "limit_down": _parse_flag(row["limit_down"], "limit_down"),
                    }
                except Exception as exc:
                    raise ValueError(f"历史标记CSV第{line}行无效: {exc}") from exc
        return cls(rows)

    def __call__(self, code: str, session_date: date) -> dict[str, bool]:
        if not isinstance(code, str) or not code or type(session_date) is not date:
            raise ValueError("历史交易标记查询参数无效")
        flags = self._records.get((code, session_date))
        if flags is None:
            raise ValueError(f"缺少可信历史交易标记: {code} {session_date}")
        return dict(flags)

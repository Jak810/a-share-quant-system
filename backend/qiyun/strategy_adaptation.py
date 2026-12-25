"""Regime-aware strategy evidence and guarded adaptation proposals.

This module records realized research outcomes. It never changes live weights,
creates orders, or treats in-sample results as validation evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
import sqlite3
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class TradeObservation:
    event_id: str
    strategy_id: str
    regime: str
    occurred_at: datetime
    net_pnl: float
    source_ref: str
    partition: str = "research"

    def __post_init__(self) -> None:
        if not all(isinstance(x, str) and x.strip() for x in
                   (self.event_id, self.strategy_id, self.regime, self.source_ref)):
            raise ValueError("事件ID、策略、市场状态和来源不能为空")
        if (not isinstance(self.occurred_at, datetime)
                or self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None):
            raise ValueError("成交观察时间必须为带时区datetime")
        if (isinstance(self.net_pnl, bool)
                or not isinstance(self.net_pnl, (int, float))
                or not math.isfinite(self.net_pnl)):
            raise ValueError("净盈亏必须是有限数值且不得为bool")
        if not isinstance(self.partition, str) or self.partition not in {"research", "train", "validation", "test"}:
            raise ValueError("未知样本分区")


@dataclass(frozen=True)
class Performance:
    strategy_id: str
    regime: str
    partition: str
    trades: int
    wins: int
    net_pnl: float
    gross_profit: float
    gross_loss: float
    max_drawdown: float

    @property
    def win_rate(self) -> float | None:
        return self.wins / self.trades if self.trades else None

    @property
    def profit_factor(self) -> float | None:
        if self.gross_loss == 0:
            return None if self.gross_profit == 0 else math.inf
        return self.gross_profit / self.gross_loss


@dataclass(frozen=True)
class AdaptationProposal:
    strategy_id: str
    regime: str
    current_weight: float
    proposed_weight: float
    status: str
    reason: str


class StrategyEvidenceStore:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(path))
        self._db.execute("""CREATE TABLE IF NOT EXISTS strategy_observations (
            event_id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, regime TEXT NOT NULL,
            occurred_at TEXT NOT NULL, net_pnl REAL NOT NULL, source_ref TEXT NOT NULL,
            partition_name TEXT NOT NULL)""")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_strategy_evidence ON strategy_observations(strategy_id, regime, partition_name, occurred_at)")
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS strategy_observations_no_update
            BEFORE UPDATE ON strategy_observations
            BEGIN SELECT RAISE(ABORT,'strategy evidence is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS strategy_observations_no_delete
            BEFORE DELETE ON strategy_observations
            BEGIN SELECT RAISE(ABORT,'strategy evidence is append-only'); END;
        """)
        self._db.commit()

    def append(self, item: TradeObservation) -> bool:
        try:
            self._db.execute("INSERT INTO strategy_observations VALUES (?, ?, ?, ?, ?, ?, ?)",
                (item.event_id, item.strategy_id, item.regime, item.occurred_at.isoformat(),
                 item.net_pnl, item.source_ref, item.partition))
            self._db.commit()
            return True
        except sqlite3.IntegrityError:
            # Idempotent only for the exact same event. Conflicting reuse is rejected.
            row = self._db.execute("SELECT strategy_id, regime, occurred_at, net_pnl, source_ref, partition_name FROM strategy_observations WHERE event_id=?", (item.event_id,)).fetchone()
            expected = (item.strategy_id, item.regime, item.occurred_at.isoformat(), item.net_pnl, item.source_ref, item.partition)
            if row == expected:
                return False
            raise ValueError("事件ID已存在但内容冲突")

    def performance(self, strategy_id: str, regime: str, partition: str = "research") -> Performance:
        rows = self._db.execute("SELECT occurred_at, net_pnl FROM strategy_observations WHERE strategy_id=? AND regime=? AND partition_name=? ORDER BY occurred_at, event_id",
                                (strategy_id, regime, partition)).fetchall()
        pnls = [float(row[1]) for row in rows]
        equity = peak = 0.0
        max_dd = 0.0
        for pnl in pnls:
            equity += pnl
            peak = max(peak, equity)
            if peak > 0:
                max_dd = max(max_dd, (peak - equity) / peak)
        return Performance(strategy_id, regime, partition, len(pnls),
                           sum(p > 0 for p in pnls), sum(pnls),
                           sum(p for p in pnls if p > 0),
                           abs(sum(p for p in pnls if p < 0)), max_dd)

    def close(self) -> None:
        self._db.close()


def propose_regime_weight(store: StrategyEvidenceStore, strategy_id: str, regime: str,
                          current_weight: float, min_train: int = 30,
                          min_test: int = 20, max_step: float = 0.05) -> AdaptationProposal:
    if (isinstance(current_weight, bool)
            or not isinstance(current_weight, (int, float))
            or not math.isfinite(current_weight) or not 0 <= current_weight <= 1):
        raise ValueError("当前权重必须是[0,1]内的有限数值且不得为bool")
    if (isinstance(max_step, bool) or not isinstance(max_step, (int, float))
            or not math.isfinite(max_step) or not 0 < max_step <= 0.25):
        raise ValueError("调整步长必须是(0,0.25]内的有限数值且不得为bool")
    for name, value in (("min_train", min_train), ("min_test", min_test)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name}必须为正整数且不得为bool")
    if not isinstance(store, StrategyEvidenceStore):
        raise TypeError("store必须为StrategyEvidenceStore")
    if (not isinstance(strategy_id, str) or not strategy_id.strip()
            or not isinstance(regime, str) or not regime.strip()):
        raise ValueError("策略和市场状态标识必须为非空字符串")
    train = store.performance(strategy_id, regime, "train")
    test = store.performance(strategy_id, regime, "test")
    if train.trades < min_train or test.trades < min_test:
        return AdaptationProposal(strategy_id, regime, current_weight, current_weight,
            "research_only_insufficient_evidence",
            f"样本不足：训练{train.trades}/{min_train}，独立测试{test.trades}/{min_test}")
    if train.net_pnl <= 0 or test.net_pnl <= 0 or test.max_drawdown > 0.15:
        return AdaptationProposal(strategy_id, regime, current_weight,
            max(0.0, current_weight - max_step), "research_only_validation_failed",
            "训练或独立测试净收益未为正，或独立测试回撤超过15%；仅提出研究性下调")
    return AdaptationProposal(strategy_id, regime, current_weight,
        min(1.0, current_weight + max_step), "research_only_pending_human_approval",
        "训练与独立测试均为正且测试回撤受控；仍需多重检验、成本敏感性分析和人工审批")

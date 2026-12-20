"""Versioned, auditable contracts between Qiyun system modules.

These are internal data contracts, not broker APIs. They deliberately carry
source/time/quality/provenance fields so downstream modules can reject weak data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class QualityStatus(str, Enum):
    VALID = "valid"
    DEGRADED = "degraded"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class DecisionAction(str, Enum):
    OBSERVE = "observe"
    BUY_CANDIDATE = "buy_candidate"
    HOLD = "hold"
    REDUCE_CANDIDATE = "reduce_candidate"
    EXIT_CANDIDATE = "exit_candidate"
    REJECT = "reject"


def _aware(value: datetime, field_name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} 必须是带时区的 datetime")


def _nonempty(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} 不能为空")


@dataclass(frozen=True)
class MarketDataContract:
    schema_version: str
    instrument: str
    market: str
    interval: str
    timestamp: datetime
    source: str
    currency: str
    adjustment: str
    delayed: bool | None
    values: dict[str, Any] = field(default_factory=dict)
    batch_id: str = ""

    def __post_init__(self) -> None:
        _nonempty(self.schema_version, "schema_version")
        _nonempty(self.instrument, "instrument")
        _nonempty(self.market, "market")
        _nonempty(self.interval, "interval")
        _nonempty(self.source, "source")
        _nonempty(self.adjustment, "adjustment")
        _aware(self.timestamp, "timestamp")
        if self.delayed not in (True, False, None):
            raise ValueError("delayed 只能为 true/false/unknown")


@dataclass(frozen=True)
class DataQualityContract:
    schema_version: str
    batch_id: str
    status: QualityStatus
    checked_at: datetime
    source: str
    issues: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()
    stale_seconds: float | None = None

    def __post_init__(self) -> None:
        _aware(self.checked_at, "checked_at")
        _nonempty(self.batch_id, "batch_id")
        _nonempty(self.source, "source")
        if self.stale_seconds is not None and self.stale_seconds < 0:
            raise ValueError("stale_seconds 不得为负数")
        if self.status == QualityStatus.REJECTED and not (self.issues or self.missing_fields):
            raise ValueError("REJECTED 数据质量必须记录问题或缺失字段")


@dataclass(frozen=True)
class MarketStateContract:
    schema_version: str
    as_of: datetime
    benchmark: str
    regime: str
    confidence: float
    risk_multiplier: float
    evidence: tuple[str, ...]
    input_batch_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _aware(self.as_of, "as_of")
        if not 0 <= self.confidence <= 1 or not 0 <= self.risk_multiplier <= 1:
            raise ValueError("confidence 和 risk_multiplier 必须在0到1之间")
        if not self.evidence or not self.input_batch_ids:
            raise ValueError("市场状态必须带证据和输入批次追溯")


@dataclass(frozen=True)
class OpportunityContract:
    schema_version: str
    instrument: str
    as_of: datetime
    direction: str
    score: float
    strategy_ids: tuple[str, ...]
    evidence: tuple[str, ...]
    invalidation: str

    def __post_init__(self) -> None:
        _aware(self.as_of, "as_of")
        if not 0 <= self.score <= 100:
            raise ValueError("机会评分必须在0到100之间")
        if not self.strategy_ids or not self.evidence or not self.invalidation.strip():
            raise ValueError("机会必须包含策略来源、证据和失效条件")


@dataclass(frozen=True)
class ResearchReportContract:
    schema_version: str
    report_id: str
    created_at: datetime
    question: str
    conclusion: str
    evidence_refs: tuple[str, ...]
    limitations: tuple[str, ...]
    author_module: str

    def __post_init__(self) -> None:
        _aware(self.created_at, "created_at")
        for name in ("report_id", "question", "conclusion", "author_module"):
            _nonempty(getattr(self, name), name)
        if not self.evidence_refs:
            raise ValueError("研究报告必须包含证据引用")


@dataclass(frozen=True)
class StrategyArtifactContract:
    schema_version: str
    strategy_id: str
    version: str
    status: str
    code_hash: str
    parameter_hash: str
    created_at: datetime
    validation_report_id: str | None = None
    approved_by: str | None = None

    def __post_init__(self) -> None:
        _aware(self.created_at, "created_at")
        for name in ("strategy_id", "version", "status", "code_hash", "parameter_hash"):
            _nonempty(getattr(self, name), name)
        if self.status in {"candidate", "validated"} and self.approved_by:
            raise ValueError("候选/已验证策略不能伪装成已审批发布")
        if self.status == "production" and not (self.validation_report_id and self.approved_by):
            raise ValueError("生产策略必须有验证报告和审批人")


@dataclass(frozen=True)
class DecisionPlanContract:
    schema_version: str
    decision_id: str
    instrument: str
    created_at: datetime
    action: DecisionAction
    quantity: int
    rationale: tuple[str, ...]
    risk_authorization_id: str | None = None

    def __post_init__(self) -> None:
        _aware(self.created_at, "created_at")
        if self.quantity < 0:
            raise ValueError("quantity 不得为负数")
        if self.action == DecisionAction.BUY_CANDIDATE and self.quantity <= 0:
            raise ValueError("买入候选必须有正数量")
        if self.action in {DecisionAction.OBSERVE, DecisionAction.REJECT} and self.quantity != 0:
            raise ValueError("观察/拒绝动作数量必须为0")
        if not self.rationale:
            raise ValueError("决策计划必须记录理由")


@dataclass(frozen=True)
class RiskAuthorizationContract:
    schema_version: str
    authorization_id: str
    issued_at: datetime
    expires_at: datetime
    stage: str
    allowed_instruments: tuple[str, ...]
    max_order_value: float
    max_total_exposure: float
    human_approval_required: bool
    constraints: tuple[str, ...]

    def __post_init__(self) -> None:
        _aware(self.issued_at, "issued_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.issued_at:
            raise ValueError("授权到期时间必须晚于签发时间")
        if self.max_order_value < 0 or not 0 <= self.max_total_exposure <= 1:
            raise ValueError("授权金额或总敞口限制无效")
        if self.stage == "manual_live" and not self.human_approval_required:
            raise ValueError("人工实盘阶段必须要求逐笔人工批准")
        if self.stage == "guarded_auto":
            raise ValueError("当前版本不签发自动执行授权")


@dataclass(frozen=True)
class ExecutionReportContract:
    schema_version: str
    execution_id: str
    decision_id: str
    reported_at: datetime
    mode: str
    status: str
    requested_quantity: int
    filled_quantity: int
    average_price: float | None
    fees: float | None
    source: str

    def __post_init__(self) -> None:
        _aware(self.reported_at, "reported_at")
        if self.mode not in {"paper", "shadow", "manual_confirmed"}:
            raise ValueError("当前版本不接受未受控的执行模式")
        if self.requested_quantity < 0 or not 0 <= self.filled_quantity <= self.requested_quantity:
            raise ValueError("成交数量超出委托数量")
        if self.average_price is not None and self.average_price <= 0:
            raise ValueError("成交均价必须为正数")
        if self.fees is not None and self.fees < 0:
            raise ValueError("费用不得为负数")

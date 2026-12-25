"""Fail-closed pre-trade review gate. Produces review records only; never authorizes or submits orders."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import hashlib
import json
from math import isfinite
from numbers import Integral, Real
from typing import Mapping

from .models import AuthorizationStage, MAX_ORDER_SHARES


class CheckStatus(str, Enum):
    PASS = "PASS"
    DEFERRED = "DEFERRED"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class EvidenceCheck:
    status: CheckStatus
    evidence_hash: str
    as_of: datetime
    detail: str = ""


@dataclass(frozen=True)
class PreTradeReview:
    review_id: str
    status: str
    checks: tuple[tuple[str, str], ...]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    order_intent: Mapping[str, object]
    created_at: datetime
    order_created: bool = False
    broker_authorized: bool = False


REQUIRED_CHECKS = (
    "market_data", "data_quality", "market_regime", "strategy_research",
    "out_of_sample_validation", "portfolio_risk", "capital_allocation", "risk_policy",
    "central_risk_budget", "exposure_ledgers",
)


def _aware(value: datetime) -> bool:
    return (isinstance(value, datetime) and value.tzinfo is not None
            and value.utcoffset() is not None)


def _finite_price(value: object) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value)) and float(value) > 0
    except (TypeError, ValueError, OverflowError):
        return False


def build_pretrade_review(
    *,
    order_intent: Mapping[str, object],
    checks: Mapping[str, EvidenceCheck],
    stage: AuthorizationStage,
    now: datetime,
    max_evidence_age_seconds: int = 900,
) -> PreTradeReview:
    """Aggregate upstream evidence into a human-review packet, never an execution permission."""
    if not _aware(now):
        raise ValueError("now必须包含时区")
    if (isinstance(max_evidence_age_seconds, bool)
            or not isinstance(max_evidence_age_seconds, int)
            or max_evidence_age_seconds <= 0):
        raise ValueError("证据有效期必须为正数")
    blockers: list[str] = []
    warnings: list[str] = []
    results: list[tuple[str, str]] = []

    if not isinstance(order_intent, Mapping):
        blockers.append("交易意图必须为映射类型")
        intent: Mapping[str, object] = {}
    else:
        intent = order_intent
    review_intent = dict(intent)
    if not isinstance(checks, Mapping):
        blockers.append("证据检查必须为映射类型")
        checks = {}
    if not isinstance(stage, AuthorizationStage):
        blockers.append("未知授权阶段")
    elif stage == AuthorizationStage.ANALYSIS:
        blockers.append("分析阶段不生成交易前审查包")
    elif stage == AuthorizationStage.GUARDED_AUTO:
        blockers.append("当前系统禁止自动交易授权")
    elif stage not in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}:
        blockers.append("未知授权阶段")

    required_intent = ("code", "side", "shares", "limit_price", "reason")
    for key in required_intent:
        value = intent.get(key)
        if key not in intent or value is None or (isinstance(value, str) and not value.strip()):
            blockers.append(f"交易意图缺少字段：{key}")
    code = intent.get("code")
    side = intent.get("side")
    shares = intent.get("shares")
    price = intent.get("limit_price")
    reason = intent.get("reason")
    if not isinstance(code, str) or not code.strip():
        blockers.append("交易意图证券代码无效")
    if not isinstance(side, str) or side not in {"buy", "sell"}:
        blockers.append("交易意图方向无效")
    if (isinstance(shares, bool) or not isinstance(shares, Integral)
            or not 1 <= shares <= MAX_ORDER_SHARES):
        blockers.append("交易意图数量必须为支持范围内的正整数")
    elif side == "buy" and shares % 100:
        blockers.append("普通A股买入数量必须为100股整数倍")
    elif isinstance(shares, Integral):
        shares = int(shares)
    if not _finite_price(price):
        blockers.append("交易意图价格必须为有限正数")
    if not isinstance(reason, str) or not reason.strip():
        blockers.append("交易意图原因无效")

    if any(not isinstance(key, str) for key in checks):
        blockers.append("证据检查名称必须为字符串")
    unknown = sorted(key for key in checks if isinstance(key, str) and key not in REQUIRED_CHECKS)
    if unknown:
        warnings.append("忽略未定义的证据检查项：" + ",".join(unknown))
    for name in REQUIRED_CHECKS:
        item = checks.get(name)
        if item is None:
            results.append((name, CheckStatus.UNKNOWN.value))
            blockers.append(f"缺少必需证据：{name}")
            continue
        if not isinstance(item, EvidenceCheck):
            results.append((name, CheckStatus.UNKNOWN.value))
            blockers.append(f"{name}证据检查对象类型无效")
            continue
        if not isinstance(item.status, CheckStatus):
            results.append((name, CheckStatus.UNKNOWN.value))
            blockers.append(f"{name}检查状态类型无效")
            continue
        results.append((name, item.status.value))
        if not isinstance(item.evidence_hash, str) or not item.evidence_hash or len(item.evidence_hash) != 64:
            blockers.append(f"{name}证据哈希缺失或格式错误")
        else:
            try:
                int(item.evidence_hash, 16)
            except ValueError:
                blockers.append(f"{name}证据哈希不是SHA-256十六进制")
        if not _aware(item.as_of):
            blockers.append(f"{name}证据时间缺少时区")
        else:
            age = (now.astimezone(timezone.utc) - item.as_of.astimezone(timezone.utc)).total_seconds()
            if age < -5:
                blockers.append(f"{name}证据时间在未来")
            elif age > max_evidence_age_seconds:
                blockers.append(f"{name}证据已过期")
        if item.status == CheckStatus.DEFERRED:
            if stage == AuthorizationStage.PAPER and name in {"central_risk_budget", "exposure_ledgers"}:
                warnings.append(f"{name}将在PAPER订单准入事务内重新核验")
            else:
                blockers.append(f"{name}检查状态为DEFERRED，当前阶段不允许延后核验")
        elif item.status != CheckStatus.PASS:
            blockers.append(f"{name}检查状态为{item.status.value}，不允许通过")
        if item.detail and isinstance(item.detail, str):
            warnings.append(f"{name}：{item.detail}")
        elif not isinstance(item.detail, str):
            blockers.append(f"{name}证据说明类型无效")

    if stage == AuthorizationStage.MANUAL_LIVE:
        warnings.append("实盘阶段仅生成待人工复核资料；本系统不签发券商授权、不创建或提交订单")
    elif stage == AuthorizationStage.PAPER:
        warnings.append("模拟阶段审查结果不代表真实成交或实盘授权")

    canonical = {
        "intent": {str(key): repr(value) for key, value in intent.items()},
        "checks": [(n, s) for n, s in results],
        "created_at": now.astimezone(timezone.utc).isoformat(),
    }
    review_id = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    status = "READY_FOR_HUMAN_REVIEW" if not blockers else "BLOCKED"
    return PreTradeReview(review_id, status, tuple(results), tuple(blockers), tuple(warnings),
                          review_intent, now, False, False)

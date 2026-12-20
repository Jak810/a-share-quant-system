"""Fail-closed pre-trade review gate. Produces review records only; never authorizes or submits orders."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Mapping

from .models import AuthorizationStage


class CheckStatus(str, Enum):
    PASS = "PASS"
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
    "out_of_sample_validation", "portfolio_risk", "capital_allocation",
)


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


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
    if max_evidence_age_seconds <= 0:
        raise ValueError("证据有效期必须为正数")
    blockers: list[str] = []
    warnings: list[str] = []
    results: list[tuple[str, str]] = []

    if stage == AuthorizationStage.ANALYSIS:
        blockers.append("分析阶段不生成交易前审查包")
    elif stage == AuthorizationStage.GUARDED_AUTO:
        blockers.append("当前系统禁止自动交易授权")
    elif stage not in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}:
        blockers.append("未知授权阶段")

    required_intent = ("code", "side", "shares", "limit_price", "reason")
    for key in required_intent:
        if key not in order_intent or order_intent[key] in (None, ""):
            blockers.append(f"交易意图缺少字段：{key}")
    try:
        code = str(order_intent.get("code", ""))
        side = str(order_intent.get("side", ""))
        shares = int(order_intent.get("shares", 0))
        price = float(order_intent.get("limit_price", 0))
        if not code or side not in {"buy", "sell"} or shares <= 0 or price <= 0:
            blockers.append("交易意图参数无效")
        if side == "buy" and shares % 100:
            blockers.append("普通A股买入数量必须为100股整数倍")
    except (TypeError, ValueError, OverflowError):
        blockers.append("交易意图数量或价格格式无效")

    unknown = sorted(set(checks) - set(REQUIRED_CHECKS))
    if unknown:
        warnings.append("忽略未定义的证据检查项：" + ",".join(unknown))
    for name in REQUIRED_CHECKS:
        item = checks.get(name)
        if item is None:
            results.append((name, CheckStatus.UNKNOWN.value))
            blockers.append(f"缺少必需证据：{name}")
            continue
        results.append((name, item.status.value))
        if not item.evidence_hash or len(item.evidence_hash) != 64:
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
        if item.status != CheckStatus.PASS:
            blockers.append(f"{name}检查状态为{item.status.value}，不允许通过")
        if item.detail:
            warnings.append(f"{name}：{item.detail}")

    if stage == AuthorizationStage.MANUAL_LIVE:
        warnings.append("实盘阶段仅生成待人工复核资料；本系统不签发券商授权、不创建或提交订单")
    elif stage == AuthorizationStage.PAPER:
        warnings.append("模拟阶段审查结果不代表真实成交或实盘授权")

    canonical = {
        "intent": dict(order_intent),
        "checks": [(n, s) for n, s in results],
        "created_at": now.astimezone(timezone.utc).isoformat(),
    }
    review_id = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    status = "READY_FOR_HUMAN_REVIEW" if not blockers else "BLOCKED"
    return PreTradeReview(review_id, status, tuple(results), tuple(blockers), tuple(warnings),
                          dict(order_intent), now, False, False)

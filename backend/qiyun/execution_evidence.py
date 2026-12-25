"""Independent execution-report evidence contract.

A signed post-fill account snapshot is not proof of an individual execution.
This module defines the canonical report contract and the independent-verifier
boundary. It intentionally does not trust dataclass construction or signatures
supplied by callers; production must inject an independent verifier.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from typing import Protocol


@dataclass(frozen=True)
class ExecutionReport:
    account_id: str
    source_id: str
    broker_execution_id: str
    source_sequence: int
    cumulative_filled_quantity: int
    order_id: str
    instrument: str
    side: str
    quantity: int
    price: str
    fees: str
    executed_at: datetime
    nonce: str
    content_sha256: str
    source_signature: str
    # Exact broker-signed bytes; mandatory for the production envelope adapter.
    # Optional only to preserve legacy PAPER fixtures and test adapters.
    signed_envelope: bytes | None = None


class ExecutionReportVerifier(Protocol):
    """Production adapter backed by an independently governed trust root.

    is_source_authorized is an early account/source scope gate. The verify
    operation MUST independently re-read current trust state and key status
    (including expiry and revocation) as part of signature verification. This
    second check is required to close the revocation race between the two calls.
    Implementations must use asymmetric broker verification keys held outside
    this application; test fixtures are not production trust roots.
    """

    def is_source_authorized(self, account_id: str, source_id: str) -> bool:
        """Resolve the source against the current account trust registry."""

    def verify(self, report: ExecutionReport) -> bool:
        """Atomically re-check current source/key trust and verify signed body."""


def _canonical_text(value: object, name: str, *, limit: int = 256) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name}必须为规范化的非空字符串")
    return value


def _decimal(value: str, name: str, *, nonnegative: bool = False) -> Decimal:
    if (not isinstance(value, str) or not value or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name}必须为规范化十进制字符串")
    try:
        number = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name}格式无效") from exc
    if not number.is_finite() or (number < 0 if nonnegative else number <= 0):
        raise ValueError(f"{name}必须为有限{'非负' if nonnegative else '正'}数")
    return number


def execution_report_payload(report: ExecutionReport) -> dict:
    return {
        "account_id": report.account_id,
        "source_id": report.source_id,
        "broker_execution_id": report.broker_execution_id,
        "source_sequence": report.source_sequence,
        "cumulative_filled_quantity": report.cumulative_filled_quantity,
        "order_id": report.order_id,
        "instrument": report.instrument,
        "side": report.side,
        "quantity": report.quantity,
        "price": report.price,
        "fees": report.fees,
        "executed_at": (
            report.executed_at.astimezone(timezone.utc).isoformat()
            if isinstance(report.executed_at, datetime)
            and report.executed_at.tzinfo is not None
            and report.executed_at.utcoffset() is not None
            else None
        ),
        "nonce": report.nonce,
    }


def execution_report_sha256(report: ExecutionReport) -> str:
    body = json.dumps(execution_report_payload(report), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(body.encode("utf-8")).hexdigest()


def verify_execution_report(*, report: ExecutionReport, verifier: ExecutionReportVerifier,
                             account_id: str, order_id: str, instrument: str, side: str,
                             quantity: int, price, fees, executed_at: datetime,
                             prior_cumulative_quantity: int = 0,
                             include_receipt: bool = False):
    """Validate exact report/order/fill binding; optionally return its verifier receipt.

    The independent verifier must return the literal boolean True. This helper
    is a contract primitive, not a replacement for atomic ledger integration.
    """
    if not isinstance(report, ExecutionReport):
        raise ValueError("成交执行报告类型无效")
    if verifier is None or not callable(getattr(verifier, "verify", None)):
        raise PermissionError("缺少独立成交执行报告验证器")
    for field in ("account_id", "source_id", "broker_execution_id", "order_id",
                  "instrument", "side", "nonce", "source_signature"):
        _canonical_text(getattr(report, field), f"成交执行报告字段:{field}")
    for field, value in (("account_id", account_id), ("order_id", order_id),
                         ("instrument", instrument), ("side", side)):
        _canonical_text(value, f"待入账成交字段:{field}")
    if (isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0):
        raise ValueError("待入账成交数量必须为正整数")
    if (report.signed_envelope is not None
            and (not isinstance(report.signed_envelope, bytes)
                 or not 1 <= len(report.signed_envelope) <= 65536)):
        raise ValueError("signed_envelope必须为1至65536字节")
    if report.side not in {"BUY", "SELL"} or report.side != side:
        raise ValueError("成交执行方向与订单不一致")
    if (isinstance(report.source_sequence, bool) or not isinstance(report.source_sequence, int)
            or isinstance(report.cumulative_filled_quantity, bool)
            or not isinstance(report.cumulative_filled_quantity, int)
            or report.source_sequence < 1 or report.cumulative_filled_quantity < 1):
        raise ValueError("成交来源序号和累计成交数量必须为正整数")
    if (isinstance(prior_cumulative_quantity, bool)
            or not isinstance(prior_cumulative_quantity, int) or prior_cumulative_quantity < 0):
        raise ValueError("此前累计成交数量必须为非负整数")
    if isinstance(report.quantity, bool) or not isinstance(report.quantity, int) or report.quantity <= 0:
        raise ValueError("成交报告数量必须为正整数")
    if report.account_id != account_id or report.order_id != order_id or report.instrument != instrument:
        raise ValueError("成交报告账户/订单/证券绑定不一致")
    if report.quantity != quantity or report.cumulative_filled_quantity != prior_cumulative_quantity + quantity:
        raise ValueError("成交报告本次数量或累计成交数量不一致")
    if (not isinstance(report.executed_at, datetime)
            or report.executed_at.tzinfo is None or report.executed_at.utcoffset() is None):
        raise ValueError("成交报告执行时间必须带时区")
    if (not isinstance(executed_at, datetime)
            or executed_at.tzinfo is None or executed_at.utcoffset() is None):
        raise ValueError("待入账成交执行时间必须带时区")
    if report.executed_at.astimezone(timezone.utc) != executed_at.astimezone(timezone.utc):
        raise ValueError("成交报告执行时间与待入账成交不一致")
    if _decimal(report.price, "成交报告价格") != _decimal(str(price), "入账价格"):
        raise ValueError("成交报告价格与待入账成交不一致")
    if _decimal(report.fees, "成交报告费用", nonnegative=True) != _decimal(str(fees), "入账费用", nonnegative=True):
        raise ValueError("成交报告费用与待入账成交不一致")
    if (not isinstance(report.content_sha256, str) or len(report.content_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in report.content_sha256)):
        raise ValueError("成交执行报告内容哈希格式无效")
    digest = execution_report_sha256(report)
    if report.content_sha256 != digest:
        raise ValueError("成交执行报告内容哈希不匹配")
    source_authorizer = getattr(verifier, "is_source_authorized", None)
    if not callable(source_authorizer):
        raise PermissionError("缺少独立账户-成交来源信任注册表")
    try:
        source_accepted = source_authorizer(account_id, report.source_id)
    except Exception as exc:
        raise PermissionError("成交来源身份注册表查询异常") from exc
    if source_accepted is not True:
        raise PermissionError("成交报告来源未获该账户授权")
    receipt = None
    receipt_verifier = getattr(verifier, "verify_with_receipt", None)
    try:
        if callable(receipt_verifier):
            receipt = receipt_verifier(report)
            accepted = receipt is not None
        else:
            accepted = verifier.verify(report)
    except Exception as exc:
        raise PermissionError("独立成交执行报告验证异常") from exc
    if accepted is not True:
        raise PermissionError("成交执行报告来源身份/签名验证失败")
    return (digest, receipt) if include_receipt else digest

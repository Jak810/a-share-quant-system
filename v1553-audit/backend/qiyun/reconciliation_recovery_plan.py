"""Read-only, fail-closed recovery planning for quarantined execution reports.

This module never writes ledgers, consumes authorization nonces, resolves
quarantine, releases reservations, or unlocks accounts. Local SQLite access is
opened in read-only mode. Successful test verifiers do not constitute production
broker trust roots, authenticated human identity, KMS/HSM, WORM, or HA controls.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import math
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Protocol
from types import MappingProxyType
from urllib.parse import quote

from .reconciliation_importer import (
    ReconciliationAuthorizationEnvelope,
    ReconciliationImportScope,
)
from .reconciliation_security import (
    AuthorizationSignatureVerifier,
    BrokerExecutionEvidenceVerifier,
    verify_broker_execution_evidence,
    verify_authorization_signature,
)


_REQUIRED_SNAPSHOT_COVERAGE = (
    "cash", "positions", "orders", "open_orders", "fees",
    "reservations", "risk_budgets",
)
_PRODUCTION_BLOCKERS = (
    "生产券商信任根及密钥撤销/轮换服务未接入",
    "生产KMS/HSM签名与授权密钥生命周期未接入",
    "双审批人尚无独立身份提供方与真实自然人认证",
    "WORM原始证据归档及保留策略未部署",
    "跨主机事务协调、fencing及HA故障恢复未验收",
    "独立全账户复核与单独双人解锁流程未实现",
)


class BrokerAccountSnapshotVerifier(Protocol):
    def verify_with_receipt(self, *, snapshot: bytes, account_id: str):
        """Verify broker signature/source identity and return an independent receipt."""


@dataclass(frozen=True)
class RecoveryPlan:
    plan_digest: str
    quarantine_id: int
    account_id: str
    order_id: str
    fill_id: str
    evidence_digest: str
    signed_envelope_digest: str | None
    broker_snapshot_digest: str | None
    snapshot_receipt_digest: str | None
    authorization_digest: str | None
    authorization_scope_digest: str
    authorization_nonce_state: str
    ledger_fingerprint: str
    ledger_impact_preview: object
    evidence_refs: tuple[str, ...]
    blockers: tuple[str, ...]
    executable: bool = False


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _sha256(data: bytes) -> str:
    return sha256(data).hexdigest()


def _json_safe(value: object):
    if isinstance(value, bytes):
        return {"binary_sha256": _sha256(value), "binary_length": len(value)}
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("ledger contains a non-finite floating-point value")
        return value
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    raise TypeError("ledger contains an unsupported SQLite value type")


def _freeze(value: object):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    return value


def _aware(value: object, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"{field}必须为带时区ISO-8601时间") from None
    else:
        raise ValueError(f"{field}必须为带时区ISO-8601时间")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field}必须为带时区ISO-8601时间")
    return parsed.astimezone(timezone.utc)


def _read_only_connection(database: str | Path) -> sqlite3.Connection:
    path = Path(database).resolve()
    # URI-encode the absolute path so reserved characters cannot alter URI options.
    uri = "file:" + quote(path.as_posix(), safe="/:") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def _ledger_fingerprint(db: sqlite3.Connection, account_id: str) -> tuple[str, dict, tuple[str, ...]]:
    tables = (
        ("accounting_accounts", "account_id"),
        ("accounting_lots", "account_id"),
        ("accounting_fills", "account_id"),
        ("lifecycle_orders", "account_id"),
        ("lifecycle_fills", "order_id"),
        ("reservations", "account_id"),
        ("fills", "reservation_id"),
        ("budget_limits", "account_id"),
        ("budget_events", "account_id"),
        ("budget_releases", "reservation_id"),
        ("execution_report_quarantine", "account_id"),
        ("execution_report_quarantine_resolutions", "account_id"),
        ("execution_report_evidence", "account_id"),
        ("fill_portfolio_risk_evidence", "account_id"),
        ("lifecycle_authoritative_reports", "account_id"),
        ("lifecycle_events", "account_id"),
        ("risk_control_events", "account_id"),
        ("internal_audit_runs", "account_id"),
        ("unified_fill_commits", "order_id"),
        ("reconciliation_locks", "account_id"),
        ("risk_control_locks", "account_id"),
    )
    present = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    material = {}
    counts = {}
    schema_blockers = []
    for table, key in tables:
        if table not in present:
            material[table] = {"missing": True}
            counts[table] = 0
            schema_blockers.append("账本指纹缺少必要表:" + table)
            continue
        columns = {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}
        if key not in columns:
            material[table] = {"missing_key": key}
            counts[table] = 0
            schema_blockers.append("账本指纹表缺少账户关联键:" + table + "." + key)
            continue
        if table == "lifecycle_fills":
            rows = db.execute(
                "SELECT lf.* FROM lifecycle_fills lf JOIN lifecycle_orders lo "
                "ON lo.order_id=lf.order_id WHERE lo.account_id=?",
                (account_id,),
            ).fetchall()
        elif table in {"fills", "budget_releases"}:
            rows = db.execute(
                f'SELECT t.* FROM "{table}" t JOIN reservations r '
                'ON r.reservation_id=t.reservation_id WHERE r.account_id=?',
                (account_id,),
            ).fetchall()
        elif table == "unified_fill_commits":
            rows = db.execute(
                "SELECT * FROM unified_fill_commits WHERE order_id IN "
                "(SELECT order_id FROM lifecycle_orders WHERE account_id=?)",
                (account_id,),
            ).fetchall()
        else:
            rows = db.execute(
                f'SELECT * FROM "{table}" WHERE "{key}"=?',
                (account_id,),
            ).fetchall()
        material[table] = sorted(
            ({key: _json_safe(value) for key, value in dict(row).items()} for row in rows),
            key=_canonical_json,
        )
        counts[table] = len(rows)
    return _sha256(_canonical_json(material)), counts, tuple(schema_blockers)


def prepare_recovery_plan(
    *, database: str | Path, quarantine_id: int,
    scope: ReconciliationImportScope,
    authorization_envelope: ReconciliationAuthorizationEnvelope | None,
    authorization_verifier: AuthorizationSignatureVerifier | None,
    broker_snapshot: bytes | None,
    snapshot_verifier: BrokerAccountSnapshotVerifier | None,
    broker_evidence_verifier: BrokerExecutionEvidenceVerifier | None,
    now: datetime,
    max_snapshot_age_seconds: int = 60,
) -> RecoveryPlan:
    """Build a deterministic read-only plan; it cannot authorize or execute recovery."""
    if isinstance(quarantine_id, bool) or not isinstance(quarantine_id, int) or quarantine_id <= 0:
        raise ValueError("quarantine_id必须为正整数")
    if not isinstance(scope, ReconciliationImportScope):
        raise TypeError("scope必须为ReconciliationImportScope")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now必须为带时区datetime")
    if (isinstance(max_snapshot_age_seconds, bool)
            or not isinstance(max_snapshot_age_seconds, int)
            or not 1 <= max_snapshot_age_seconds <= 3600):
        raise ValueError("max_snapshot_age_seconds必须为1至3600的整数")

    blockers = list(_PRODUCTION_BLOCKERS)
    evidence_refs: list[str] = []
    snapshot_digest = None
    snapshot_receipt_digest = None
    auth_digest = None
    signed_digest = None
    preview = {}
    row_data = None
    nonce_state = "NOT_PROVIDED"

    with closing(_read_only_connection(database)) as db:
        # Pin all subsequent reads to one SQLite snapshot; avoid mixing ledger
        # states if another process commits between the quarantine and ledger scans.
        db.execute("BEGIN")
        row = db.execute(
            """SELECT quarantine_id,fill_id,account_id,order_id,source_id,
                      broker_execution_id,source_sequence,cumulative_filled_quantity,
                      report_sha256,evidence_payload,evidence_payload_sha256,
                      signed_envelope,signed_envelope_sha256
               FROM execution_report_quarantine WHERE quarantine_id=?""",
            (quarantine_id,),
        ).fetchone()
        if row is None:
            raise KeyError("指定隔离成交记录不存在")
        row_data = dict(row)
        fingerprint, counts, schema_blockers = _ledger_fingerprint(db, scope.account_id)
        blockers.extend(schema_blockers)
        if authorization_envelope is not None:
            table_exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reconciliation_consumed_nonces'"
            ).fetchone()
            if table_exists is None:
                nonce_state = "LEDGER_MISSING"
            else:
                namespace = f"{scope.environment}:{scope.broker_source_id}:{scope.account_id}"
                consumed = db.execute(
                    "SELECT 1 FROM reconciliation_consumed_nonces WHERE namespace=? AND nonce=?",
                    (namespace, authorization_envelope.nonce),
                ).fetchone()
                nonce_state = "CONSUMED" if consumed is not None else "UNUSED"
        preview["ledger_counts"] = counts
        preview["current_ledger_fingerprint"] = fingerprint
        preview["would_add_fill_quantity"] = None
        preview["would_book_price"] = None
        preview["would_book_fees"] = None
        preview["would_release_reservation"] = False
        preview["would_unlock_account"] = False
        preview["ledger_writes_performed"] = False

    if row_data["account_id"] != scope.account_id or row_data["order_id"] != scope.order_id:
        blockers.append("隔离记录与请求账户/订单不匹配")
    if row_data["source_id"] != scope.broker_source_id:
        blockers.append("隔离记录与请求券商来源不匹配")

    raw = row_data["evidence_payload"]
    raw_digest = row_data["evidence_payload_sha256"]
    report = None
    if not isinstance(raw, bytes) or not raw or not isinstance(raw_digest, str):
        blockers.append("隔离成交缺少原始规范化报告字节或摘要")
    elif _sha256(raw) != raw_digest or raw_digest != row_data["report_sha256"] or raw_digest != scope.evidence_digest:
        blockers.append("隔离成交报告摘要、内容或授权范围不一致")
    else:
        evidence_refs.append("quarantine:" + str(quarantine_id) + ":payload:" + raw_digest)
        try:
            report = json.loads(raw.decode("utf-8"))
            if not isinstance(report, dict) or _canonical_json(report) != raw:
                raise ValueError("报告不是规范JSON")
        except Exception:
            blockers.append("隔离成交报告不是可验证的规范JSON")
            report = None

    if report is not None:
        bindings = {
            "account_id": row_data["account_id"],
            "order_id": row_data["order_id"],
            "source_id": row_data["source_id"],
            "broker_execution_id": row_data["broker_execution_id"],
            "source_sequence": row_data["source_sequence"],
            "cumulative_filled_quantity": row_data["cumulative_filled_quantity"],
        }
        for field, expected in bindings.items():
            if report.get(field) != expected:
                blockers.append("原始成交报告与隔离记录字段不一致:" + field)
        try:
            quantity = report["quantity"]
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                raise ValueError
            if quantity > row_data["cumulative_filled_quantity"]:
                raise ValueError
            price = report["price"]
            fees = report["fees"]
            if not isinstance(price, str) or not isinstance(fees, str):
                raise ValueError
            parsed_price = Decimal(price)
            parsed_fees = Decimal(fees)
            if (not parsed_price.is_finite() or parsed_price <= 0
                    or not parsed_fees.is_finite() or parsed_fees < 0):
                raise ValueError
            if report.get("side") not in {"BUY", "SELL"}:
                raise ValueError
            if not isinstance(report.get("instrument"), str) or not report["instrument"]:
                raise ValueError
            if _aware(report["executed_at"], "executed_at") > _aware(now.isoformat(), "now"):
                raise ValueError
            preview["would_add_fill_quantity"] = quantity
            preview["would_book_price"] = price
            preview["would_book_fees"] = fees
        except Exception:
            blockers.append("成交数量、价格、费用或执行时间字段无效")

    envelope = row_data["signed_envelope"]
    envelope_digest = row_data["signed_envelope_sha256"]
    if not isinstance(envelope, bytes) or not envelope:
        blockers.append("隔离记录缺少原始券商签名信封")
    elif _sha256(envelope) != envelope_digest:
        blockers.append("原始券商签名信封摘要不匹配")
    else:
        signed_digest = envelope_digest
        evidence_refs.append("quarantine:" + str(quarantine_id) + ":signed-envelope:" + signed_digest)
        if broker_evidence_verifier is None:
            blockers.append("缺少独立券商原始成交签名与来源验证器")
        else:
            try:
                verified_digest = verify_broker_execution_evidence(
                    scope=scope, evidence=envelope, verifier=broker_evidence_verifier
                )
                if verified_digest != signed_digest:
                    raise PermissionError
                evidence_refs.append("broker-execution-verification:" + signed_digest)
            except Exception:
                blockers.append("原始券商成交信封独立签名/来源验证失败")

    snapshot_payload = None
    if not isinstance(broker_snapshot, bytes) or not broker_snapshot:
        blockers.append("缺少券商签名的完整账户快照")
    else:
        snapshot_digest = _sha256(broker_snapshot)
        try:
            snapshot_payload = json.loads(broker_snapshot.decode("utf-8"))
            if not isinstance(snapshot_payload, dict) or _canonical_json(snapshot_payload) != broker_snapshot:
                raise ValueError
        except Exception:
            blockers.append("券商账户快照不是规范JSON")
            snapshot_payload = None
        if snapshot_verifier is None or not callable(getattr(snapshot_verifier, "verify_with_receipt", None)):
            blockers.append("缺少独立券商账户快照签名验证器及receipt")
        else:
            try:
                receipt = snapshot_verifier.verify_with_receipt(
                    snapshot=broker_snapshot, account_id=scope.account_id
                )
                verified_at = _aware(getattr(receipt, "verified_at", None), "verified_at")
                key_id = getattr(receipt, "key_id", None)
                registry_version = getattr(receipt, "registry_version", None)
                source_id = getattr(receipt, "source_id", None)
                if (getattr(receipt, "snapshot_sha256", None) != snapshot_digest
                        or source_id != scope.broker_source_id
                        or not isinstance(key_id, str) or not key_id or key_id != key_id.strip()
                        or not isinstance(registry_version, int)
                        or isinstance(registry_version, bool)
                        or registry_version <= 0
                        or verified_at > now.astimezone(timezone.utc)):
                    raise PermissionError
                receipt_material = {
                    "snapshot_sha256": snapshot_digest, "source_id": source_id,
                    "key_id": key_id, "registry_version": registry_version,
                    "verified_at": verified_at.isoformat(),
                }
                snapshot_receipt_digest = _sha256(_canonical_json(receipt_material))
                evidence_refs.append("broker-snapshot:" + snapshot_digest)
                evidence_refs.append("broker-verifier-receipt:" + snapshot_receipt_digest)
            except Exception:
                blockers.append("券商账户快照独立验证receipt缺失、异常或绑定不匹配")

    if snapshot_payload is not None:
        try:
            if snapshot_payload.get("account_id") != scope.account_id:
                raise ValueError("account_id")
            if snapshot_payload.get("source_id") != scope.broker_source_id:
                raise ValueError("source_id")
            if (snapshot_payload.get("stream_namespace") != scope.stream_namespace
                    or snapshot_payload.get("stream_id") != scope.stream_id
                    or str(snapshot_payload.get("stream_epoch")) != scope.stream_epoch):
                raise ValueError("stream fencing")
            observed = _aware(snapshot_payload.get("observed_at"), "observed_at")
            age = (now.astimezone(timezone.utc) - observed).total_seconds()
            if age < -5 or age > max_snapshot_age_seconds:
                raise ValueError("snapshot stale")
            snapshot_sequence = snapshot_payload.get("source_sequence")
            if (isinstance(snapshot_sequence, bool) or not isinstance(snapshot_sequence, int)
                    or snapshot_sequence <= 0):
                raise ValueError("snapshot source sequence invalid")
            lineage = snapshot_payload.get("source_lineage")
            if (not isinstance(lineage, list) or not lineage
                    or any(not isinstance(item, str) or not item or item != item.strip()
                           or any(ord(char) < 32 or ord(char) == 127 for char in item)
                           for item in lineage)
                    or len(lineage) != len(set(lineage))
                    or scope.broker_source_id not in lineage):
                raise ValueError("snapshot source lineage invalid")
            if report is not None:
                if _aware(report.get("executed_at"), "executed_at") > observed:
                    raise ValueError("snapshot predates reported execution")
                report_sequence = row_data["source_sequence"]
                if (isinstance(report_sequence, bool) or not isinstance(report_sequence, int)
                        or report_sequence <= 0 or snapshot_sequence < report_sequence):
                    raise ValueError("snapshot source sequence predates quarantined execution")
            coverage = snapshot_payload.get("coverage")
            if (not isinstance(coverage, list)
                    or len(coverage) != len(_REQUIRED_SNAPSHOT_COVERAGE)
                    or any(not isinstance(item, str) for item in coverage)
                    or set(coverage) != set(_REQUIRED_SNAPSHOT_COVERAGE)):
                raise ValueError("coverage incomplete")
            for field in ("cash", "positions", "orders", "open_orders", "fees", "reservations", "risk_budgets"):
                if field not in snapshot_payload:
                    raise ValueError(field)
            cash = Decimal(str(snapshot_payload["cash"]))
            if not cash.is_finite() or cash < 0:
                raise ValueError("cash invalid")
            for field in ("positions", "orders", "open_orders", "fees", "reservations", "risk_budgets"):
                if not isinstance(snapshot_payload[field], list):
                    raise ValueError(field + " invalid")
            position_ids = []
            for position in snapshot_payload["positions"]:
                if not isinstance(position, dict):
                    raise ValueError("position row invalid")
                instrument = position.get("instrument")
                quantity = position.get("quantity")
                if (not isinstance(instrument, str) or not instrument
                        or isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0):
                    raise ValueError("position identity/quantity invalid")
                position_ids.append(instrument)
            if len(position_ids) != len(set(position_ids)):
                raise ValueError("duplicate positions")
            matching_orders = [item for item in snapshot_payload["orders"]
                               if isinstance(item, dict) and item.get("order_id") == scope.order_id]
            if len(matching_orders) != 1:
                raise ValueError("order missing/duplicate")
            order = matching_orders[0]
            if report is not None:
                order_quantity = order.get("quantity")
                filled_quantity = order.get("filled_quantity")
                if (order.get("instrument") != report.get("instrument")
                        or order.get("side") != report.get("side")
                        or isinstance(order_quantity, bool) or not isinstance(order_quantity, int)
                        or isinstance(filled_quantity, bool) or not isinstance(filled_quantity, int)
                        or order_quantity < row_data["cumulative_filled_quantity"]
                        or filled_quantity < row_data["cumulative_filled_quantity"]):
                    raise ValueError("order terms/cumulative fill mismatch")
            preview["broker_snapshot_observed_at"] = observed.isoformat()
            preview["broker_snapshot_source_sequence"] = snapshot_sequence
            preview["broker_snapshot_source_lineage"] = tuple(lineage)
            preview["broker_order_status"] = order.get("status")
        except Exception as exc:
            blockers.append("券商账户快照不完整、过期或与订单不匹配:" + str(exc))

    authorization_scope_material = {
        "quarantine_id": quarantine_id,
        "environment": scope.environment,
        "broker_source_id": scope.broker_source_id,
        "account_id": scope.account_id,
        "order_id": scope.order_id,
        "stream_namespace": scope.stream_namespace,
        "stream_id": scope.stream_id,
        "stream_epoch": scope.stream_epoch,
        "evidence_digest": raw_digest,
        "signed_envelope_digest": signed_digest,
        "broker_snapshot_digest": snapshot_digest,
        "snapshot_receipt_digest": snapshot_receipt_digest,
        "ledger_fingerprint": preview["current_ledger_fingerprint"],
        "ledger_impact_preview": preview,
    }
    authorization_scope_digest = _sha256(_canonical_json(authorization_scope_material))
    if authorization_envelope is not None and nonce_state != "UNUSED":
        blockers.append("授权nonce状态不可用或已消费:" + nonce_state)
    if authorization_envelope is None or authorization_verifier is None:
        blockers.append("缺少绑定本恢复计划摘要的独立双人签名授权验证")
    elif report is not None:
        try:
            authorization_envelope.validate_scope(
                scope, requested_quantity=preview["would_add_fill_quantity"], now=now
            )
            if authorization_envelope.recovery_plan_digest != authorization_scope_digest:
                raise PermissionError("双人授权未绑定当前恢复计划摘要")
            auth_digest = verify_authorization_signature(
                envelope=authorization_envelope, verifier=authorization_verifier
            )
            evidence_refs.append("authorization:" + auth_digest)
        except Exception:
            blockers.append("双人授权签名、身份、范围、计划摘要或有效期验证失败")

    plan_material = {
        "authorization_scope_digest": authorization_scope_digest,
        "authorization_nonce_state": nonce_state,
        "quarantine_id": quarantine_id,
        "account_id": scope.account_id,
        "order_id": scope.order_id,
        "fill_id": row_data["fill_id"],
        "evidence_digest": raw_digest,
        "signed_envelope_digest": signed_digest,
        "broker_snapshot_digest": snapshot_digest,
        "snapshot_receipt_digest": snapshot_receipt_digest,
        "authorization_digest": auth_digest,
        "ledger_fingerprint": preview["current_ledger_fingerprint"],
        "ledger_impact_preview": preview,
        "evidence_refs": evidence_refs,
        "blockers": sorted(set(blockers)),
        "executable": False,
    }
    digest = _sha256(_canonical_json(plan_material))
    return RecoveryPlan(
        plan_digest=digest, quarantine_id=quarantine_id,
        account_id=scope.account_id, order_id=scope.order_id,
        fill_id=row_data["fill_id"], evidence_digest=str(raw_digest or ""),
        signed_envelope_digest=signed_digest,
        broker_snapshot_digest=snapshot_digest,
        snapshot_receipt_digest=snapshot_receipt_digest,
        authorization_digest=auth_digest,
        ledger_fingerprint=preview["current_ledger_fingerprint"],
        authorization_scope_digest=authorization_scope_digest,
        authorization_nonce_state=nonce_state,
        ledger_impact_preview=_freeze(preview),
        evidence_refs=tuple(evidence_refs),
        blockers=tuple(sorted(set(blockers))),
        executable=False,
    )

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
        ("accounting_events", "account_id"),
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


def _cross_ledger_audit(
    db: sqlite3.Connection, account_id: str,
) -> tuple[tuple[str, ...], dict | None]:
    """Read-only reconciliation of fill, order, budget and accounting books."""
    issues: list[str] = []
    account = db.execute(
        "SELECT initial_cash,cash,realized_pnl FROM accounting_accounts WHERE account_id=?",
        (account_id,),
    ).fetchone()
    if account is None:
        return ("会计账户不存在，无法验证现金与持仓账本",), None

    accounting = {
        row["fill_id"]: row for row in db.execute(
            "SELECT fill_id,instrument,side,quantity,price,fees,executed_at,payload_sha256,realized_pnl "
            "FROM accounting_fills WHERE account_id=?", (account_id,)
        ).fetchall()
    }
    try:
        recorded_realized = Decimal(account["realized_pnl"])
        fill_realized = [Decimal(row["realized_pnl"]) for row in accounting.values()]
        if (not recorded_realized.is_finite()
                or not all(value.is_finite() for value in fill_realized)
                or sum(fill_realized, Decimal("0")) != recorded_realized):
            issues.append("会计账户已实现盈亏与全部成交明细汇总不一致")
    except Exception:
        issues.append("会计账户或成交明细已实现盈亏不可解析")

    lifecycle_rows = db.execute(
        "SELECT lf.fill_id,lf.quantity,lf.risk_amount,lf.payload_sha256,lf.order_id,"
        "lo.filled_quantity,lo.instrument,lo.side,lo.reservation_id "
        "FROM lifecycle_fills lf JOIN lifecycle_orders lo ON lo.order_id=lf.order_id "
        "WHERE lo.account_id=?", (account_id,)
    ).fetchall()
    lifecycle = {row["fill_id"]: row for row in lifecycle_rows}
    risk_rows = db.execute(
        "SELECT f.fill_id,f.payload_sha256,f.risk_amount,f.reservation_id "
        "FROM fills f JOIN reservations r ON r.reservation_id=f.reservation_id "
        "WHERE r.account_id=?", (account_id,)
    ).fetchall()
    risk_fills = {row["fill_id"]: row for row in risk_rows}
    commits = {
        row["fill_id"]: row for row in db.execute(
            "SELECT c.fill_id,c.order_id,c.payload_sha256,c.result_json "
            "FROM unified_fill_commits c JOIN lifecycle_orders o ON o.order_id=c.order_id "
            "WHERE o.account_id=?", (account_id,)
        ).fetchall()
    }

    books = {
        "会计": set(accounting),
        "订单生命周期": set(lifecycle),
        "风险预算": set(risk_fills),
        "统一成交提交": set(commits),
    }
    expected_ids = set(accounting)
    for name, ids in books.items():
        if ids != expected_ids:
            issues.append(
                "跨账本成交ID不一致:" + name
                + ":missing=" + str(len(expected_ids - ids))
                + ",extra=" + str(len(ids - expected_ids))
            )

    for fill_id in sorted(expected_ids & set(lifecycle)):
        arow, lrow = accounting[fill_id], lifecycle[fill_id]
        if (arow["quantity"], arow["instrument"], arow["side"]) != (
                lrow["quantity"], lrow["instrument"], lrow["side"]):
            issues.append("会计与订单生命周期成交数量/证券/方向不一致:" + fill_id)
    if set(accounting) & set(lifecycle) & set(risk_fills):
        try:
            life_risk = {
                key: Decimal(lifecycle[key]["risk_amount"])
                for key in set(accounting) & set(lifecycle) & set(risk_fills)
            }
            budget_risk = {
                key: Decimal(risk_fills[key]["risk_amount"])
                for key in set(accounting) & set(lifecycle) & set(risk_fills)
            }
            if life_risk != budget_risk:
                issues.append("成交风险金额在订单与预算账本之间不一致")
        except Exception:
            issues.append("成交风险金额不可解析")
    for fill_id in sorted(expected_ids & set(commits) & set(lifecycle)):
        commit = commits[fill_id]
        life = lifecycle[fill_id]
        if (commit["order_id"] != life["order_id"]
                or (risk_fills[fill_id]["reservation_id"] if fill_id in risk_fills else None) != life["reservation_id"]):
            issues.append("统一提交/预算成交与订单预留关联不一致:" + fill_id)
        try:
            payload = json.loads(commit["result_json"])
            detail = accounting[fill_id]
            if (payload.get("price") != detail["price"]
                    or payload.get("fees") != detail["fees"]
                    or payload.get("executed_at") != detail["executed_at"]):
                issues.append("统一提交与会计账本价格/费用/执行时间不一致:" + fill_id)
        except Exception:
            issues.append("统一成交提交结果不可解析:" + fill_id)

    order_rows = db.execute(
        "SELECT order_id,filled_quantity FROM lifecycle_orders WHERE account_id=?",
        (account_id,),
    ).fetchall()
    for order in order_rows:
        actual = sum(
            row["quantity"] for row in lifecycle_rows
            if row["order_id"] == order["order_id"]
        )
        if actual != order["filled_quantity"]:
            issues.append("订单累计成交数量与成交明细不一致:" + order["order_id"])

    reservations = db.execute(
        "SELECT reservation_id,amount,remaining,committed,status,asset_type,strategy_id "
        "FROM reservations WHERE account_id=?", (account_id,),
    ).fetchall()
    for reservation in reservations:
        try:
            amount, remaining, recorded = map(
                Decimal, (reservation["amount"], reservation["remaining"], reservation["committed"])
            )
            calculated = sum(
                (Decimal(row["risk_amount"]) for row in risk_rows
                 if row["reservation_id"] == reservation["reservation_id"]),
                Decimal("0"),
            )
            values = (amount, remaining, recorded, calculated)
            if (not all(value.is_finite() for value in values)
                    or min(values) < 0 or recorded != calculated
                    or remaining + recorded > amount):
                issues.append("预算预留累计/成交风险额不一致:" + reservation["reservation_id"])
            if reservation["status"] == "UNKNOWN":
                issues.append("存在未解决的UNKNOWN风险预留:" + reservation["reservation_id"])
        except Exception:
            issues.append("预留账本提交风险额无效:" + reservation["reservation_id"])

    for limit in db.execute(
        "SELECT scope,scope_key,limit_amount,reserved_amount,committed_amount "
        "FROM budget_limits WHERE account_id=?", (account_id,),
    ).fetchall():
        try:
            maximum, reserved, committed = map(
                Decimal, (limit["limit_amount"], limit["reserved_amount"], limit["committed_amount"])
            )
            if (not all(value.is_finite() for value in (maximum, reserved, committed))
                    or min(maximum, reserved, committed) < 0 or reserved + committed > maximum):
                issues.append("预算层级余额非法或超限:" + limit["scope"] + ":" + limit["scope_key"])
            if limit["scope"] == "ACCOUNT":
                selected = reservations
            elif limit["scope"] == "ASSET":
                selected = [item for item in reservations if item["asset_type"] == limit["scope_key"]]
            else:
                selected = [item for item in reservations if item["strategy_id"] == limit["scope_key"]]
            expected_reserved = sum((Decimal(item["remaining"]) for item in selected), Decimal("0"))
            expected_committed = sum((Decimal(item["committed"]) for item in selected), Decimal("0"))
            if reserved != expected_reserved or committed != expected_committed:
                issues.append("预算层级汇总与预留账不一致:" + limit["scope"] + ":" + limit["scope_key"])
        except Exception:
            issues.append("预算层级数值不可解析:" + limit["scope"] + ":" + limit["scope_key"])

    event_rows = db.execute(
        "SELECT event_id,fill_id,event_type,payload FROM accounting_events "
        "WHERE account_id=? ORDER BY event_id", (account_id,),
    ).fetchall()
    event_counts: dict[str, int] = {}
    event_payloads: dict[str, dict] = {}
    opened_events = 0
    for event in event_rows:
        try:
            payload = json.loads(event["payload"])
            if not isinstance(payload, dict):
                raise ValueError
        except Exception:
            issues.append("会计事件载荷不可解析:" + str(event["event_id"]))
            continue
        if event["event_type"] == "ACCOUNT_OPENED":
            opened_events += 1
            try:
                if (event["fill_id"] is not None
                        or Decimal(payload["initial_cash"]) != Decimal(account["initial_cash"])):
                    raise ValueError
            except Exception:
                issues.append("会计开户事件与初始资金不一致")
            continue
        if event["event_type"] != "UNIFIED_FILL_POSTED" or not event["fill_id"]:
            issues.append("会计事件包含未知或无效事件类型")
            continue
        event_counts[event["fill_id"]] = event_counts.get(event["fill_id"], 0) + 1
        event_payloads[event["fill_id"]] = payload
    if opened_events != 1:
        issues.append("会计账户缺少唯一开户事件")
    for fill_id in expected_ids:
        if event_counts.get(fill_id) != 1:
            issues.append("会计成交缺少唯一不可变入账事件:" + fill_id)
    if set(event_counts) - expected_ids:
        issues.append("会计事件存在无对应成交的入账记录")
    try:
        event_cash = Decimal(account["initial_cash"])
        for event in event_rows:
            if event["event_type"] == "ACCOUNT_OPENED":
                continue
            if event["event_type"] != "UNIFIED_FILL_POSTED" or not event["fill_id"]:
                continue
            fill_id = event["fill_id"]
            if fill_id not in accounting:
                continue
            detail = accounting[fill_id]
            payload = event_payloads.get(fill_id)
            if payload is None:
                continue
            expected_fields = {
                "fill_id": fill_id, "quantity": detail["quantity"],
                "price": detail["price"], "fees": detail["fees"],
                "executed_at": detail["executed_at"],
            }
            for field, expected in expected_fields.items():
                if payload.get(field) != expected:
                    issues.append("会计事件与成交明细字段不一致:" + fill_id + ":" + field)
            commit = commits.get(fill_id)
            if commit is not None:
                try:
                    commit_payload = json.loads(commit["result_json"])
                    for field in ("order_id", "quantity", "price", "fees", "executed_at",
                                  "risk_amount", "cash_after", "realized_pnl"):
                        if payload.get(field) != commit_payload.get(field):
                            issues.append("会计事件与统一提交结果不一致:" + fill_id + ":" + field)
                except Exception:
                    issues.append("统一成交提交结果不可解析:" + fill_id)
            cash_before = Decimal(payload["cash_before"])
            cash_after = Decimal(payload["cash_after"])
            gross = Decimal(detail["price"]) * detail["quantity"]
            fees = Decimal(detail["fees"])
            calculated_after = (
                cash_before - gross - fees if detail["side"] == "BUY"
                else cash_before + gross - fees
            )
            if (not cash_before.is_finite() or not cash_after.is_finite()
                    or cash_before != event_cash or calculated_after != cash_after):
                issues.append("会计事件现金流水链断裂或金额不一致:" + fill_id)
            event_cash = cash_after
        if event_cash != Decimal(account["cash"]):
            issues.append("会计事件现金流水终值与账户余额不一致")
    except Exception:
        issues.append("会计事件现金流水包含无效金额或缺少必要字段")

    expected_positions: dict[str, int] = {}
    try:
        initial_cash = Decimal(account["initial_cash"])
        recorded_cash = Decimal(account["cash"])
        calculated_cash = initial_cash
        for row in accounting.values():
            quantity = row["quantity"]
            if (isinstance(quantity, bool) or not isinstance(quantity, int)
                    or quantity <= 0 or row["side"] not in {"BUY", "SELL"}):
                raise ValueError("fill quantity/side invalid")
            price = Decimal(row["price"])
            fees = Decimal(row["fees"])
            if not price.is_finite() or price <= 0 or not fees.is_finite() or fees < 0:
                raise ValueError("fill price/fees invalid")
            gross = price * quantity
            calculated_cash += (-(gross + fees) if row["side"] == "BUY" else gross - fees)
            delta = quantity if row["side"] == "BUY" else -quantity
            expected_positions[row["instrument"]] = expected_positions.get(row["instrument"], 0) + delta
        if (not initial_cash.is_finite() or not recorded_cash.is_finite()
                or calculated_cash != recorded_cash):
            issues.append("现金账本余额与初始资金及全部成交现金流不一致")
    except Exception:
        issues.append("现金账本包含无效初始资金、成交价格、费用或数量")

    positions: dict[str, int] = {}
    lots = db.execute(
        "SELECT instrument,quantity,unit_cost,source_fill_id FROM accounting_lots "
        "WHERE account_id=?", (account_id,)
    ).fetchall()
    for lot in lots:
        try:
            cost = Decimal(lot["unit_cost"])
            source = accounting.get(lot["source_fill_id"])
            if (not isinstance(lot["instrument"], str) or not lot["instrument"]
                    or isinstance(lot["quantity"], bool) or not isinstance(lot["quantity"], int)
                    or lot["quantity"] <= 0 or not cost.is_finite() or cost <= 0
                    or source is None or source["side"] != "BUY"
                    or source["instrument"] != lot["instrument"]):
                raise ValueError
            positions[lot["instrument"]] = positions.get(lot["instrument"], 0) + lot["quantity"]
        except Exception:
            issues.append("持仓批次无效或无法关联原始买入成交")
    normalized_expected_positions = {
        key: value for key, value in expected_positions.items() if value != 0
    }
    if any(value < 0 for value in normalized_expected_positions.values()):
        issues.append("会计成交累计数量产生负持仓")
    if normalized_expected_positions != positions:
        issues.append("持仓批次汇总与全部会计买卖成交数量不一致")
    local_orders = {
        row["order_id"]: {
            "instrument": row["instrument"], "side": row["side"],
            "quantity": row["quantity"], "filled_quantity": row["filled_quantity"],
            "status": row["status"], "reservation_id": row["reservation_id"],
        }
        for row in db.execute(
            "SELECT order_id,instrument,side,quantity,filled_quantity,status,reservation_id "
            "FROM lifecycle_orders WHERE account_id=?", (account_id,)
        ).fetchall()
    }
    return tuple(sorted(set(issues))), {
        "cash": str(recorded_cash),
        "positions": dict(sorted(positions.items())),
        "orders": local_orders,
    }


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
    if not isinstance(database, (str, Path)):
        raise TypeError("database必须为str或Path")
    raw_database = str(database)
    if (not raw_database or raw_database != raw_database.strip()
            or raw_database == ":memory:" or raw_database.startswith("file:")
            or any(ord(char) == 0 for char in raw_database)):
        raise ValueError("恢复计划只接受规范的持久化SQLite文件路径")
    database_path = Path(raw_database).expanduser().resolve()
    if not database_path.is_file():
        raise FileNotFoundError("恢复计划数据库文件不存在")
    database = database_path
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
        consistency_issues, local_account_state = _cross_ledger_audit(db, scope.account_id)
        blockers.extend(consistency_issues)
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
        preview["local_account_state_before_recovery"] = local_account_state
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
            # The snapshot contract is a complete account image, not a collection
            # of loosely typed arrays. Reject duplicate or malformed rows before
            # deriving any recovery impact.
            for field in ("orders", "open_orders", "fees", "reservations", "risk_budgets"):
                rows = snapshot_payload[field]
                if any(not isinstance(item, dict) for item in rows):
                    raise ValueError(field + " contains a non-object row")
                canonical_rows = [_canonical_json(item) for item in rows]
                if len(canonical_rows) != len(set(canonical_rows)):
                    if field == "orders":
                        raise ValueError("order missing/duplicate")
                    if field == "open_orders":
                        raise ValueError("open order missing/duplicate")
                    raise ValueError(field + " contains duplicate rows")
            # Validate natural identities and monetary invariants, not merely
            # byte-for-byte duplicate rows. Two rows with the same fee/reservation
            # key but altered amounts are still a duplicate logical record.
            identity_fields = {
                "fees": ("fee_id",),
                "reservations": ("reservation_id",),
                "risk_budgets": ("scope", "scope_key"),
            }
            for field, keys in identity_fields.items():
                identities = []
                for item in snapshot_payload[field]:
                    values = tuple(item.get(key) for key in keys)
                    if any(not isinstance(value, str) or not value or value != value.strip()
                           or any(ord(char) < 32 or ord(char) == 127 for char in value)
                           for value in values):
                        raise ValueError(field + " contains missing or malformed identity")
                    identities.append(values)
                if len(identities) != len(set(identities)):
                    raise ValueError(field + " contains duplicate logical identities")

            def snapshot_amount(value, field, *, positive=False):
                if isinstance(value, bool):
                    raise ValueError(field + " amount is invalid")
                amount = Decimal(str(value))
                if (not amount.is_finite() or (amount <= 0 if positive else amount < 0)):
                    raise ValueError(field + " amount is invalid")
                return amount

            for fee in snapshot_payload["fees"]:
                snapshot_amount(fee.get("amount"), "fee")
            for reservation in snapshot_payload["reservations"]:
                amount = snapshot_amount(reservation.get("amount"), "reservation", positive=True)
                remaining = snapshot_amount(reservation.get("remaining"), "reservation")
                committed = snapshot_amount(reservation.get("committed"), "reservation")
                if remaining + committed > amount:
                    raise ValueError("reservation remaining plus committed exceeds amount")
                if not isinstance(reservation.get("status"), str) or not reservation["status"]:
                    raise ValueError("reservation status is invalid")
            for budget in snapshot_payload["risk_budgets"]:
                maximum = snapshot_amount(budget.get("limit_amount"), "risk budget")
                reserved = snapshot_amount(budget.get("reserved_amount"), "risk budget")
                committed = snapshot_amount(budget.get("committed_amount"), "risk budget")
                if reserved + committed > maximum:
                    raise ValueError("risk budget reserved plus committed exceeds limit")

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
            order_ids = [item.get("order_id") for item in snapshot_payload["orders"]]
            if (any(not isinstance(value, str) or not value or value != value.strip()
                    for value in order_ids) or len(order_ids) != len(set(order_ids))):
                raise ValueError("order missing/duplicate or malformed identifiers")
            open_order_ids = [item.get("order_id") for item in snapshot_payload["open_orders"]]
            if (any(not isinstance(value, str) or not value or value != value.strip()
                    for value in open_order_ids) or len(open_order_ids) != len(set(open_order_ids))):
                raise ValueError("open-order identifiers missing/duplicate")
            order_by_id = {item["order_id"]: item for item in snapshot_payload["orders"]}
            if any(value not in order_by_id for value in open_order_ids):
                raise ValueError("open_orders contains an order absent from orders")
            if any(order_by_id[value] != item for value, item in
                   ((item["order_id"], item) for item in snapshot_payload["open_orders"])):
                raise ValueError("open_orders row differs from canonical orders row")
            matching_orders = [item for item in snapshot_payload["orders"]
                               if item.get("order_id") == scope.order_id]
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
                        or order_quantity <= 0 or filled_quantity < 0
                        or order_quantity < row_data["cumulative_filled_quantity"]):
                    raise ValueError("order terms/cumulative fill mismatch")
                local_order = (
                    local_account_state.get("orders", {}).get(scope.order_id)
                    if local_account_state is not None else None
                )
                if local_account_state is not None and local_order is None:
                    raise ValueError("local lifecycle ledger lacks the target order")
                expected_filled = (
                    local_order["filled_quantity"] + report["quantity"]
                    if local_order is not None else row_data["cumulative_filled_quantity"]
                )
                if filled_quantity != expected_filled:
                    raise ValueError("broker order filled quantity differs from local fills plus quarantined fill")
                if local_order is not None and (
                    local_order["instrument"] != order["instrument"]
                    or local_order["side"] != order["side"]
                    or local_order["quantity"] != order_quantity
                ):
                    raise ValueError("broker order terms differ from local lifecycle order")
            preview["broker_snapshot_observed_at"] = observed.isoformat()
            preview["broker_snapshot_source_sequence"] = snapshot_sequence
            preview["broker_snapshot_source_lineage"] = tuple(lineage)
            preview["broker_order_status"] = order.get("status")
            if local_account_state is not None and report is not None:
                expected_cash = Decimal(local_account_state["cash"])
                expected_positions = dict(local_account_state["positions"])
                gross = Decimal(report["price"]) * report["quantity"]
                fees = Decimal(report["fees"])
                if report["side"] == "BUY":
                    expected_cash -= gross + fees
                    expected_positions[report["instrument"]] = (
                        expected_positions.get(report["instrument"], 0) + report["quantity"]
                    )
                else:
                    expected_cash += gross - fees
                    remaining_position = (
                        expected_positions.get(report["instrument"], 0) - report["quantity"]
                    )
                    if remaining_position < 0:
                        raise ValueError("local position insufficient for quarantined sell")
                    if remaining_position:
                        expected_positions[report["instrument"]] = remaining_position
                    else:
                        expected_positions.pop(report["instrument"], None)
                broker_positions = {
                    item["instrument"]: item["quantity"]
                    for item in snapshot_payload["positions"]
                }
                if Decimal(str(snapshot_payload["cash"])) != expected_cash:
                    raise ValueError("broker cash differs from local ledger plus quarantined fill")
                if broker_positions != expected_positions:
                    raise ValueError("broker positions differ from local ledger plus quarantined fill")
                preview["expected_account_state_after_recovery"] = {
                    "cash": str(expected_cash),
                    "positions": dict(sorted(expected_positions.items())),
                }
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

"""Fail-closed, snapshot-verified atomic risk reservation + paper-order creation.

The verifier is an integration boundary: production must supply an independent
source-signature/identity verifier. No verifier means no order creation. This
module is a single-SQLite-host reference coordinator, not broker connectivity.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import math
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Protocol, Callable, Mapping

from .order_lifecycle import OrderLifecycleLedger, OrderRecord, _id
from .risk_budget import RiskBudgetLedger, _amount, _identity
from .risk_revaluation import CentralRiskRevaluationService, RiskPosition
from .risk_exposure import Holding, ETFComponentSnapshot, Component
from .unified_portfolio_risk import (
    LiquidityObservation, CorrelationObservation, UnifiedPortfolioRiskLimits,
    assess_unified_portfolio_risk,
)


@dataclass(frozen=True)
class PortfolioRiskInputs:
    """Signed look-through, classification, correlation and liquidity evidence."""
    holdings: tuple[Holding, ...]
    etf_components: dict[str, ETFComponentSnapshot]
    security_metadata: dict[str, Component]
    liquidity: dict[str, LiquidityObservation]
    correlations: tuple[CorrelationObservation, ...]
    as_of: date
    limits: UnifiedPortfolioRiskLimits = UnifiedPortfolioRiskLimits()


@dataclass(frozen=True)
class PortfolioSnapshot:
    account_id: str
    source_id: str
    observed_at: float
    nonce: str
    account_equity: str
    positions: tuple[RiskPosition, ...]
    content_sha256: str
    source_signature: str
    portfolio_risk_inputs: PortfolioRiskInputs | None = None


class PortfolioSnapshotVerifier(Protocol):
    def verify(self, snapshot: PortfolioSnapshot) -> bool:
        """Verify source identity, signature and canonical snapshot contents."""


def _portfolio_inputs_payload(inputs: PortfolioRiskInputs | None):
    if inputs is None:
        return None
    return {
        "holdings": [(h.code, h.asset_type, str(h.market_value)) for h in inputs.holdings],
        "etf_components": [(code, snap.as_of.isoformat(), snap.source, snap.version,
                            str(snap.reported_coverage),
                            [(c.code, str(c.weight), c.sector, c.themes) for c in snap.components])
                           for code, snap in sorted(inputs.etf_components.items())],
        "security_metadata": [(code, c.sector, c.themes) for code, c in sorted(inputs.security_metadata.items())],
        "liquidity": [(code, str(v.average_daily_value), v.as_of.isoformat(), v.source, v.observations)
                      for code, v in sorted(inputs.liquidity.items())],
        "correlations": [(v.left, v.right, str(v.correlation), v.observations, v.as_of.isoformat())
                         for v in sorted(inputs.correlations, key=lambda x: (x.left, x.right))],
        "as_of": inputs.as_of.isoformat(),
        "limits": {k: str(v) for k, v in vars(inputs.limits).items()},
    }


def snapshot_content_sha256(snapshot: PortfolioSnapshot) -> str:
    payload = {
        "account_id": snapshot.account_id,
        "source_id": snapshot.source_id,
        "observed_at": snapshot.observed_at,
        "nonce": snapshot.nonce,
        "account_equity": str(snapshot.account_equity),
        "positions": [
            {"instrument": p.instrument, "quantity": p.quantity,
             "market_price": str(p.market_price), "stop_price": str(p.stop_price),
             "sellable_quantity": p.sellable_quantity}
            for p in snapshot.positions
        ],
        "portfolio_risk_inputs": _portfolio_inputs_payload(snapshot.portfolio_risk_inputs),
    }
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class RiskControlledOrderCoordinator:
    """Atomically verify snapshot, revalue risk, reserve budget and create order."""

    def __init__(self, database: str | Path, *, risk_service: CentralRiskRevaluationService,
                 snapshot_verifier: PortfolioSnapshotVerifier | None,
                 max_snapshot_age_seconds: int = 30, clock=time.time, timeout: float = 10.0):
        if not isinstance(risk_service, CentralRiskRevaluationService):
            raise ValueError("必须注入中央风险重估服务")
        if snapshot_verifier is None or not callable(getattr(snapshot_verifier, "verify", None)):
            raise ValueError("必须注入可信账户快照验证器；无验证器时禁止创建订单")
        if isinstance(max_snapshot_age_seconds, bool) or not isinstance(max_snapshot_age_seconds, int) or max_snapshot_age_seconds <= 0:
            raise ValueError("快照最大有效期必须为正整数")
        self.database = str(database)
        self.risk_service = risk_service
        self.snapshot_verifier = snapshot_verifier
        self.max_snapshot_age_seconds = max_snapshot_age_seconds
        self.clock = clock
        self.timeout = timeout
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        # Ensure the canonical shared schema exists before the single transaction.
        self.budget = RiskBudgetLedger(self.database, timeout=timeout)
        self.orders = OrderLifecycleLedger(self.database, timeout=timeout)
        with self._session() as ctx:
            db = ctx.db
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS reconciliation_locks(
                account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS risk_snapshot_nonces(
                account_id TEXT NOT NULL, nonce TEXT NOT NULL, content_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(account_id, nonce))""")
            db.execute("""CREATE TABLE IF NOT EXISTS risk_control_locks(
                account_id TEXT PRIMARY KEY, locked INTEGER NOT NULL CHECK(locked IN (0,1)),
                reason TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TABLE IF NOT EXISTS risk_control_events(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                event_type TEXT NOT NULL, reason TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS risk_control_events_no_update BEFORE UPDATE ON risk_control_events BEGIN SELECT RAISE(ABORT,'risk control events are immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS risk_control_events_no_delete BEFORE DELETE ON risk_control_events BEGIN SELECT RAISE(ABORT,'risk control events are immutable'); END""")
            db.execute("""CREATE TABLE IF NOT EXISTS controlled_order_evidence(
                order_id TEXT PRIMARY KEY, snapshot_sha256 TEXT NOT NULL,
                revaluation_sha256 TEXT NOT NULL, portfolio_risk_sha256 TEXT NOT NULL,
                source_id TEXT NOT NULL,
                observed_at REAL NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(order_id) REFERENCES lifecycle_orders(order_id))""")
            evidence_columns = {row["name"] for row in db.execute("PRAGMA table_info(controlled_order_evidence)")}
            if "portfolio_risk_sha256" not in evidence_columns:
                # Backward-compatible additive migration from V1.29-V1.33 evidence.
                # Historical rows remain explicitly marked as having no V1.34 digest.
                db.execute("ALTER TABLE controlled_order_evidence ADD COLUMN portfolio_risk_sha256 TEXT NOT NULL DEFAULT ''")
            db.execute("""CREATE TRIGGER IF NOT EXISTS controlled_order_evidence_no_update BEFORE UPDATE ON controlled_order_evidence BEGIN SELECT RAISE(ABORT,'risk evidence is immutable'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS controlled_order_evidence_no_delete BEFORE DELETE ON controlled_order_evidence BEGIN SELECT RAISE(ABORT,'risk evidence is immutable'); END""")
            db.execute("COMMIT")

    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return _ConnectionContext(db)

    def create_order(self, *, account_id: str, asset_type: str, strategy_id: str,
                     reservation_idempotency_key: str, client_order_id: str,
                     instrument: str, side: str, quantity: int, price,
                     stop_price, snapshot: PortfolioSnapshot,
                     _paper_authorization_issuer: Callable | None = None,
                     _paper_approval_binding: Mapping[str, object] | None = None) -> OrderRecord:
        if _paper_authorization_issuer is None:
            raise PermissionError("纸面订单必须经PaperOrderAdmissionService签发PAPER风险授权；禁止绕过准入服务")
        from .paper_order_admission import PaperOrderAdmissionService
        issuer_owner = getattr(_paper_authorization_issuer, "__self__", None)
        issuer_function = getattr(_paper_authorization_issuer, "__func__", None)
        if (not isinstance(issuer_owner, PaperOrderAdmissionService)
                or issuer_function is not PaperOrderAdmissionService._issue_in_transaction):
            raise PermissionError("纸面订单授权签发者身份无效；必须使用受控PaperOrderAdmissionService")
        if _paper_approval_binding is not None:
            if not isinstance(_paper_approval_binding, Mapping):
                raise ValueError("人工审批绑定必须为映射")
            required_approval_fields = {
                "review_id", "approval_digest", "approval_signature_sha256",
                "issuer_id", "issuer_role", "strategy_version",
                "strategy_artifact_sha256", "issued_at", "expires_at", "nonce",
            }
            if not required_approval_fields.issubset(_paper_approval_binding):
                raise PermissionError("PAPER订单缺少完整人工审批绑定")
            if any(not isinstance(_paper_approval_binding[key], str) or not _paper_approval_binding[key]
                   for key in ("review_id", "approval_digest", "approval_signature_sha256",
                               "issuer_id", "issuer_role", "strategy_version",
                               "strategy_artifact_sha256", "nonce")):
                raise PermissionError("PAPER人工审批绑定字段无效")
            for key in ("review_id", "approval_digest", "approval_signature_sha256",
                        "strategy_artifact_sha256"):
                value = _paper_approval_binding[key]
                if len(value) != 64:
                    raise PermissionError("PAPER人工审批摘要必须为SHA-256")
                try:
                    int(value, 16)
                except ValueError as exc:
                    raise PermissionError("PAPER人工审批摘要必须为SHA-256") from exc
            issued_at = _paper_approval_binding["issued_at"]
            expires_at = _paper_approval_binding["expires_at"]
            if (isinstance(issued_at, bool) or not isinstance(issued_at, (int, float))
                    or isinstance(expires_at, bool) or not isinstance(expires_at, (int, float))
                    or not math.isfinite(float(issued_at)) or not math.isfinite(float(expires_at))
                    or expires_at <= issued_at):
                raise PermissionError("PAPER人工审批有效期无效")
        account_id = _identity(account_id, "account_id")
        strategy_id = _identity(strategy_id, "strategy_id")
        idem = _identity(reservation_idempotency_key, "reservation_idempotency_key")
        client_id = _id(client_order_id, "client_order_id")
        instrument = _id(instrument, "instrument")
        if asset_type not in {"STOCK", "ETF"} or side not in {"BUY", "SELL"}:
            raise ValueError("资产类型或交易方向无效")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValueError("quantity必须为正整数")
        if not isinstance(snapshot, PortfolioSnapshot) or snapshot.account_id != account_id:
            raise ValueError("账户快照类型或账户归属不匹配")
        if not isinstance(snapshot.source_id, str) or not snapshot.source_id.strip() or not isinstance(snapshot.nonce, str) or not snapshot.nonce.strip():
            raise ValueError("快照来源或nonce无效")
        if (isinstance(snapshot.observed_at, bool)
                or not isinstance(snapshot.observed_at, (int, float))
                or not math.isfinite(float(snapshot.observed_at))):
            raise ValueError("快照时间必须为有限数值")
        now = float(self.clock())
        if not math.isfinite(now):
            raise RuntimeError("系统时钟无效，拒绝创建订单")
        age = now - float(snapshot.observed_at)
        if age < -5 or age > self.max_snapshot_age_seconds:
            raise ValueError("账户快照过期或时间来自未来，拒绝创建订单")
        expected_snapshot_hash = snapshot_content_sha256(snapshot)
        if snapshot.content_sha256 != expected_snapshot_hash:
            raise ValueError("账户快照内容哈希不匹配")
        try:
            verified = self.snapshot_verifier.verify(snapshot)
        except Exception as exc:
            raise PermissionError("账户快照来源验证异常，拒绝创建订单") from exc
        if verified is not True:
            raise PermissionError("账户快照来源签名/身份验证失败，拒绝创建订单")

        portfolio_inputs = snapshot.portfolio_risk_inputs
        if not isinstance(portfolio_inputs, PortfolioRiskInputs):
            raise ValueError("缺少签名绑定的ETF穿透、行业主题、相关性和流动性证据，拒绝创建订单")
        if portfolio_inputs.as_of != datetime.fromtimestamp(float(snapshot.observed_at), timezone.utc).date():
            raise ValueError("组合风险证据日期与账户快照日期不一致")
        # The signed risk holdings must exactly reconcile to the account positions;
        # a caller cannot submit a smaller exposure book to bypass concentration checks.
        position_values = {p.instrument: Decimal(p.quantity) * Decimal(str(p.market_price))
                           for p in snapshot.positions if p.quantity > 0}
        holding_values = {h.code: h.market_value for h in portfolio_inputs.holdings}
        if len(position_values) != len([p for p in snapshot.positions if p.quantity > 0]) or position_values != holding_values:
            raise ValueError("组合穿透持仓与账户持仓快照不一致，拒绝创建订单")
        # Assess the projected post-order portfolio, not merely today's book.
        # A BUY adds market value and may require new ETF/metadata/liquidity/correlation
        # evidence; a SELL removes only the independently attested position value.
        projected = {h.code: h for h in portfolio_inputs.holdings}
        current_holding = projected.get(instrument)
        current_position = next((p for p in snapshot.positions if p.instrument == instrument), None)
        if side == "BUY":
            added_value = Decimal(quantity) * Decimal(str(price))
            if current_holding is not None:
                if current_holding.asset_type != asset_type:
                    raise ValueError("目标证券资产类型与当前穿透持仓不一致")
                projected[instrument] = Holding(instrument, asset_type,
                    current_holding.market_value + added_value)
            else:
                projected[instrument] = Holding(instrument, asset_type, added_value)
        else:
            if current_holding is None or current_position is None or current_position.quantity <= 0:
                raise ValueError("卖出标的未出现在已核验组合持仓中")
            if current_holding.asset_type != asset_type:
                raise ValueError("卖出标的资产类型与当前穿透持仓不一致")
            if quantity > current_position.quantity:
                raise ValueError("卖出数量超过快照持仓数量")
            per_share_value = current_holding.market_value / Decimal(current_position.quantity)
            remaining_value = current_holding.market_value - per_share_value * Decimal(quantity)
            if remaining_value < 0:
                raise ValueError("卖出后穿透持仓市值出现负数")
            if remaining_value == 0:
                projected.pop(instrument)
            else:
                projected[instrument] = Holding(instrument, asset_type, remaining_value)
        projected_holdings = tuple(projected[k] for k in sorted(projected))
        portfolio_report = assess_unified_portfolio_risk(
            projected_holdings, portfolio_inputs.etf_components,
            security_metadata=portfolio_inputs.security_metadata,
            liquidity=portfolio_inputs.liquidity,
            correlations=portfolio_inputs.correlations,
            as_of=portfolio_inputs.as_of, limits=portfolio_inputs.limits)
        if not portfolio_report.valid:
            raise ValueError("订单后统一组合风险闸门未通过：" + "; ".join(portfolio_report.blockers))

        result = self.risk_service.revalue(
            instrument=instrument, side=side, quantity=quantity, price=price,
            stop_price=stop_price, positions=snapshot.positions,
            account_equity=snapshot.account_equity, claimed_risk_amount=None)
        if not result.allowed or result.incremental_risk_charge <= 0:
            raise ValueError("中央风险重估未通过或风险预留金额无效：" + result.reason)
        policy = self.risk_service.policy
        if (result.policy_id != policy.policy_id or result.policy_version != policy.version
                or result.policy_sha256 != policy.content_sha256):
            raise ValueError("中央风险政策快照绑定不一致")
        risk = _amount(result.incremental_risk_charge, "central_risk_charge")
        request = {"account_id": account_id, "asset_type": asset_type,
                   "strategy_id": strategy_id, "reservation_idempotency_key": idem,
                   "client_order_id": client_id, "instrument": instrument, "side": side,
                   "quantity": quantity, "price": str(Decimal(str(price))),
                   "stop_price": str(Decimal(str(stop_price))), "risk": str(risk),
                   "snapshot_sha256": expected_snapshot_hash,
                   "revaluation_sha256": result.digest, "portfolio_risk_sha256": portfolio_report.evidence_digest,
                   "policy_id": result.policy_id,
                   "policy_version": result.policy_version, "policy_sha256": result.policy_sha256,
                   "human_approval": dict(_paper_approval_binding) if _paper_approval_binding is not None else None}
        request_hash = sha256(json.dumps(request, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        reservation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{account_id}|{idem}"))
        order_id = sha256(f"{account_id}|{client_id}".encode()).hexdigest()

        with self._session() as ctx:
            db = ctx.db
            db.execute("BEGIN IMMEDIATE")
            # Re-check freshness and source attestation after acquiring the write lock.
            # A snapshot that expires while waiting for SQLite must not create an order.
            tx_now = float(self.clock())
            tx_age = tx_now - float(snapshot.observed_at)
            if (not math.isfinite(tx_now) or tx_age < -5
                    or tx_age > self.max_snapshot_age_seconds):
                db.rollback()
                raise ValueError("账户快照在事务提交前已过期或系统时钟异常，拒绝创建订单")
            if _paper_approval_binding is not None:
                if (tx_now < float(_paper_approval_binding["issued_at"]) - 5
                        or tx_now >= float(_paper_approval_binding["expires_at"])):
                    db.rollback()
                    raise PermissionError("人工审批在订单事务内尚未生效或已过期")
                try:
                    approval_nonce = db.execute(
                        """SELECT approval_sha256 FROM paper_strategy_approval_nonces
                           WHERE issuer_id=? AND nonce=?""",
                        (_paper_approval_binding["issuer_id"], _paper_approval_binding["nonce"])).fetchone()
                except sqlite3.Error as exc:
                    db.rollback()
                    raise PermissionError("缺少持久化人工审批nonce记录") from exc
                if (approval_nonce is None
                        or approval_nonce["approval_sha256"] != _paper_approval_binding["approval_digest"]):
                    db.rollback()
                    raise PermissionError("订单事务内人工审批nonce或摘要记录不匹配")
            try:
                tx_verified = self.snapshot_verifier.verify(snapshot)
            except Exception as exc:
                db.rollback()
                raise PermissionError("事务内账户快照来源复核异常，拒绝创建订单") from exc
            if tx_verified is not True:
                db.rollback()
                raise PermissionError("事务内账户快照来源复核失败，拒绝创建订单")
            # Re-hash and recompute every portfolio gate under the write lock. This
            # closes mutation/TOCTOU gaps in nested mappings and evidence collections.
            if snapshot_content_sha256(snapshot) != expected_snapshot_hash:
                db.rollback()
                raise PermissionError("账户快照或组合风险证据在事务期间发生变化")
            tx_portfolio_report = assess_unified_portfolio_risk(
                projected_holdings, portfolio_inputs.etf_components,
                security_metadata=portfolio_inputs.security_metadata,
                liquidity=portfolio_inputs.liquidity,
                correlations=portfolio_inputs.correlations,
                as_of=portfolio_inputs.as_of, limits=portfolio_inputs.limits)
            if not tx_portfolio_report.valid or tx_portfolio_report.evidence_digest != portfolio_report.evidence_digest:
                db.rollback()
                raise PermissionError("事务内组合风险重估失败或证据发生变化")
            tx_result = self.risk_service.revalue(
                instrument=instrument, side=side, quantity=quantity, price=price,
                stop_price=stop_price, positions=snapshot.positions,
                account_equity=snapshot.account_equity, claimed_risk_amount=None)
            if (not tx_result.allowed or tx_result.digest != result.digest
                    or tx_result.policy_id != result.policy_id
                    or tx_result.policy_version != result.policy_version
                    or tx_result.policy_sha256 != result.policy_sha256):
                db.rollback()
                raise PermissionError("事务内中央风险重估结果发生变化")
            prior = db.execute("SELECT * FROM lifecycle_orders WHERE account_id=? AND client_order_id=?",
                               (account_id, client_id)).fetchone()
            if prior:
                if prior["request_sha256"] != request_hash:
                    db.rollback(); raise ValueError("client_order_id已用于不同风险快照或订单请求")
                db.commit()
                return self.orders.get_order(prior["order_id"])
            prior_res = db.execute("SELECT * FROM reservations WHERE account_id=? AND idempotency_key=?",
                                   (account_id, idem)).fetchone()
            if prior_res:
                db.rollback(); raise ValueError("预算幂等键已存在但没有匹配订单；需人工核查，禁止复用")
            lock = db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (account_id,)).fetchone() if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reconciliation_locks'").fetchone() else None
            if lock and lock["locked"]:
                db.rollback(); raise PermissionError("账户处于对账锁定状态，禁止创建订单")
            risk_lock = db.execute("SELECT locked FROM risk_control_locks WHERE account_id=?", (account_id,)).fetchone()
            if risk_lock and risk_lock["locked"]:
                db.rollback(); raise PermissionError("账户处于组合风险控制锁定状态，禁止创建订单")
            unknown_order = db.execute("SELECT order_id FROM lifecycle_orders WHERE account_id=? AND status='UNKNOWN' LIMIT 1",
                                       (account_id,)).fetchone()
            if unknown_order:
                db.rollback(); raise PermissionError("账户存在UNKNOWN订单，禁止新增风险；须先完成独立来源认证与对账恢复")
            nonce_row = db.execute("SELECT content_sha256 FROM risk_snapshot_nonces WHERE account_id=? AND nonce=?",
                                   (account_id, snapshot.nonce)).fetchone()
            if nonce_row:
                db.rollback(); raise PermissionError("账户快照nonce已使用，拒绝重放")
            keys = RiskBudgetLedger._keys(asset_type, strategy_id)
            budget_rows = {}
            for scope, key in keys:
                row = db.execute("SELECT * FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?",
                                 (account_id, scope, key)).fetchone()
                if row is None:
                    db.rollback(); raise ValueError(f"预算未配置：{scope}/{key}")
                available = Decimal(row["limit_amount"]) - Decimal(row["reserved_amount"]) - Decimal(row["committed_amount"])
                if risk > available:
                    db.rollback(); raise ValueError(f"中央风险预算不足：{scope}/{key}")
                budget_rows[(scope, key)] = row
            for scope, key in keys:
                row = budget_rows[(scope, key)]
                db.execute("UPDATE budget_limits SET reserved_amount=? WHERE account_id=? AND scope=? AND scope_key=?",
                           (str(Decimal(row["reserved_amount"]) + risk), account_id, scope, key))
            db.execute("INSERT INTO reservations(reservation_id,account_id,idempotency_key,asset_type,strategy_id,policy_id,policy_version,policy_sha256,amount,remaining,status) VALUES(?,?,?,?,?,?,?,?,?,?, 'OPEN')",
                       (reservation_id, account_id, idem, asset_type, strategy_id, result.policy_id,
                        result.policy_version, result.policy_sha256, str(risk), str(risk)))
            self.budget._event(db, "RISK_CONTROLLED_RESERVED", account_id, reservation_id, idem,
                               {"risk": str(risk), "snapshot_sha256": expected_snapshot_hash,
                                "revaluation_sha256": result.digest, "portfolio_risk_sha256": portfolio_report.evidence_digest,
                   "policy_id": result.policy_id,
                                "policy_version": result.policy_version, "policy_sha256": result.policy_sha256})
            db.execute("INSERT INTO lifecycle_orders(order_id,account_id,reservation_id,client_order_id,request_sha256,instrument,side,quantity,policy_id,policy_version,policy_sha256,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,'CREATED')",
                       (order_id, account_id, reservation_id, client_id, request_hash, instrument, side,
                        quantity, result.policy_id, result.policy_version, result.policy_sha256))
            self.orders._event(db, order_id, account_id, "RISK_REVALUED_ORDER_CREATED", client_id,
                               {"reservation_id": reservation_id, "risk": str(risk),
                                "snapshot_sha256": expected_snapshot_hash,
                                "revaluation_sha256": result.digest, "source_id": snapshot.source_id})
            db.execute("INSERT INTO risk_snapshot_nonces(account_id,nonce,content_sha256) VALUES(?,?,?)",
                       (account_id, snapshot.nonce, expected_snapshot_hash))
            db.execute("INSERT INTO controlled_order_evidence(order_id,snapshot_sha256,revaluation_sha256,portfolio_risk_sha256,source_id,observed_at) VALUES(?,?,?,?,?,?)",
                       (order_id, expected_snapshot_hash, result.digest, portfolio_report.evidence_digest,
                        snapshot.source_id, float(snapshot.observed_at)))
            if _paper_authorization_issuer is not None:
                _paper_authorization_issuer(db, {
                    "environment": "PAPER", "account_id": account_id, "reservation_id": reservation_id,
                    "order_id": order_id, "client_order_id": client_id, "instrument": instrument,
                    "asset_type": asset_type, "side": side, "quantity": quantity,
                    "price": str(Decimal(str(price))), "stop_price": str(Decimal(str(stop_price))),
                    "risk_amount": str(risk), "strategy_id": strategy_id,
                    "policy_id": result.policy_id, "policy_version": result.policy_version,
                    "policy_sha256": result.policy_sha256, "request_sha256": request_hash,
                    "snapshot_sha256": expected_snapshot_hash,
                    "revaluation_sha256": result.digest,
                    "portfolio_risk_sha256": portfolio_report.evidence_digest,
                    "source_id": snapshot.source_id, "observed_at": float(snapshot.observed_at),
                    "human_approval": dict(_paper_approval_binding) if _paper_approval_binding is not None else None,
                })
            db.commit()
        return self.orders.get_order(order_id)


class _ConnectionContext:
    def __init__(self, db): self.db = db
    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb): self.db.close()

"""Unsafe fixture builders isolated from the runtime package.

These helpers deliberately bypass production orchestration and are only for
constructing deterministic test states. They must never be imported by
backend/qiyun or packaged as runtime modules.
"""
import json
import hmac
from dataclasses import dataclass
import uuid
from decimal import Decimal
from hashlib import sha256
from qiyun.risk_budget import _identity, _amount, _ASSETS, Reservation
from qiyun.order_lifecycle import _id, OrderRecord

def reserve_uncontrolled_for_test(ledger, *, account_id: str, asset_type: str, strategy_id: str,
            amount: object, idempotency_key: str, policy_id: str,
            policy_version: str, policy_sha256: str) -> Reservation:
    account_id = _identity(account_id, "account_id")
    strategy_id = _identity(strategy_id, "strategy_id")
    idempotency_key = _identity(idempotency_key, "idempotency_key")
    policy_id, policy_version = _identity(policy_id, "policy_id"), _identity(policy_version, "policy_version")
    if asset_type not in _ASSETS:
        raise ValueError("asset_type仅支持STOCK/ETF")
    if not isinstance(policy_sha256, str) or len(policy_sha256) != 64:
        raise ValueError("policy_sha256必须是64位SHA-256")
    try:
        int(policy_sha256, 16)
    except ValueError:
        raise ValueError("policy_sha256格式无效") from None
    risk = _amount(amount, "amount")
    rid = str(uuid.uuid4())
    with ledger._session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM reservations WHERE account_id=? AND idempotency_key=?",
                                (account_id, idempotency_key)).fetchone()
        if existing:
            expected = (asset_type, strategy_id, policy_id, policy_version, policy_sha256, str(risk))
            actual = (existing["asset_type"], existing["strategy_id"], existing["policy_id"],
                      existing["policy_version"], existing["policy_sha256"], existing["amount"])
            if expected != actual:
                conn.rollback()
                raise ValueError("幂等键已用于不同的预算预留请求")
            conn.commit()
            return ledger._reservation(existing)
        keys = ledger._keys(asset_type, strategy_id)
        rows = {}
        for scope, key in keys:
            row = conn.execute("SELECT * FROM budget_limits WHERE account_id=? AND scope=? AND scope_key=?",
                               (account_id, scope, key)).fetchone()
            if row is None:
                conn.rollback()
                raise ValueError(f"预算未配置，拒绝预留：{scope}/{key}")
            available = Decimal(row["limit_amount"]) - Decimal(row["reserved_amount"]) - Decimal(row["committed_amount"])
            if risk > available:
                conn.rollback()
                raise ValueError(f"预算不足：{scope}/{key}可用{available}，请求{risk}")
            rows[(scope, key)] = row
        for scope, key in keys:
            row = rows[(scope, key)]
            conn.execute("UPDATE budget_limits SET reserved_amount=? WHERE account_id=? AND scope=? AND scope_key=?",
                         (str(Decimal(row["reserved_amount"]) + risk), account_id, scope, key))
        conn.execute("""INSERT INTO reservations(reservation_id,account_id,idempotency_key,asset_type,
                        strategy_id,policy_id,policy_version,policy_sha256,amount,remaining,status)
                        VALUES(?,?,?,?,?,?,?,?,?,?, 'OPEN')""",
                     (rid, account_id, idempotency_key, asset_type, strategy_id, policy_id,
                      policy_version, policy_sha256, str(risk), str(risk)))
        ledger._event(conn, "RESERVED", account_id, rid, idempotency_key,
                    {"amount": str(risk), "asset_type": asset_type, "strategy_id": strategy_id,
                     "policy_id": policy_id, "policy_version": policy_version, "policy_sha256": policy_sha256})
        conn.commit()
    return ledger.get_reservation(rid)

def create_paper_order_uncontrolled_for_test(ledger, *, reservation_id: str, client_order_id: str,
                       instrument: str, side: str, quantity: int) -> OrderRecord:
    rid, client_order_id = _id(reservation_id, "reservation_id"), _id(client_order_id, "client_order_id")
    instrument = _id(instrument, "instrument")
    if side not in {"BUY", "SELL"}:
        raise ValueError("side仅支持BUY/SELL")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity必须为正整数")
    payload = {"reservation_id": rid, "instrument": instrument, "side": side, "quantity": quantity}
    digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with ledger._session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = conn.execute("SELECT * FROM lifecycle_orders WHERE client_order_id=? AND account_id=(SELECT account_id FROM reservations WHERE reservation_id=?)",
                             (client_order_id, rid)).fetchone()
        if prior:
            if prior["request_sha256"] != digest:
                conn.rollback(); raise ValueError("client_order_id已用于不同订单请求")
            conn.commit(); return ledger._record(prior)
        reservation = conn.execute("SELECT * FROM reservations WHERE reservation_id=?", (rid,)).fetchone()
        if reservation is None:
            conn.rollback(); raise KeyError("预算预留不存在")
        lock_table = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reconciliation_locks'").fetchone()
        if lock_table:
            lock = conn.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", (reservation["account_id"],)).fetchone()
            if lock and lock["locked"]:
                conn.rollback(); raise ValueError("账户因对账异常处于锁定状态，禁止创建订单")
        if reservation["status"] != "OPEN":
            conn.rollback(); raise ValueError("只有OPEN状态的中央预算预留可创建订单")
        oid = sha256(f"{reservation['account_id']}|{client_order_id}".encode()).hexdigest()
        conn.execute("INSERT INTO lifecycle_orders(order_id,account_id,reservation_id,client_order_id,request_sha256,instrument,side,quantity,policy_id,policy_version,policy_sha256,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (oid, reservation["account_id"], rid, client_order_id, digest, instrument, side, quantity,
                      reservation["policy_id"], reservation["policy_version"], reservation["policy_sha256"], "CREATED"))
        ledger._event(conn, oid, reservation["account_id"], "PAPER_ORDER_CREATED", client_order_id, payload)
        conn.commit()
    return ledger.get_order(oid)


@dataclass(frozen=True)
class HMACFixtureApprovalVerifier:
    """Test-only HMAC approval fixture; never use as a production identity root."""
    keys: dict[str, bytes]

    def sign(self, *, approver_id: str, message: bytes) -> str:
        key = self.keys.get(approver_id)
        if not isinstance(key, bytes) or not key:
            raise ValueError("未知审批人")
        return hmac.new(key, message, sha256).hexdigest()

    def verify(self, *, approver_id: str, message: bytes, signature: str) -> bool:
        key = self.keys.get(approver_id)
        if not isinstance(key, bytes) or not key:
            return False
        expected = hmac.new(key, message, sha256).hexdigest()
        return hmac.compare_digest(expected, signature if isinstance(signature, str) else "")


@dataclass(frozen=True)
class HMACFixtureVerifier:
    """Test-only broker report HMAC fixture; never use as production broker trust."""
    keys: dict[str, bytes]

    @staticmethod
    def message(source_id, account_id, report_type, as_of, sequence, payload) -> bytes:
        from qiyun.reconciliation import _canonical
        return _canonical({"source_id": source_id, "account_id": account_id,
                           "report_type": report_type, "as_of": as_of,
                           "sequence": sequence, "payload": payload}).encode()

    def sign(self, *, source_id, account_id, report_type, as_of, sequence, payload) -> str:
        key = self.keys.get(source_id)
        if not isinstance(key, bytes) or not key:
            raise ValueError("未知证据来源")
        return hmac.new(key, self.message(source_id, account_id, report_type, as_of, sequence, payload), sha256).hexdigest()

    def verify(self, *, source_id, account_id, report_type, as_of, sequence, payload, signature) -> bool:
        key = self.keys.get(source_id)
        if not isinstance(key, bytes) or not key:
            return False
        expected = hmac.new(key, self.message(source_id, account_id, report_type, as_of, sequence, payload), sha256).hexdigest()
        return hmac.compare_digest(expected, signature if isinstance(signature, str) else "")

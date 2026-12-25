"""Fail-closed trust-boundary contracts for reconciliation recovery.

The interfaces are suitable for dependency injection, but this module does not
ship a broker trust root, KMS/HSM signer, authenticated approver directory, or
production WORM store. SQLite implementations below are durable single-host
reference adapters only. The V1.55.3 importer remains disabled and does not call
these adapters to authorize ledger writes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Protocol, runtime_checkable

from .reconciliation_importer import (
    ReconciliationAuthorizationEnvelope,
    ReconciliationImportScope,
)


@runtime_checkable
class AuthorizationSignatureVerifier(Protocol):
    def verify(self, *, canonical_payload: bytes, signature: bytes,
               approver_ids: tuple[str, ...]) -> bool:
        """Verify a signed authorization and authenticate both approver identities."""


@runtime_checkable
class BrokerExecutionEvidenceVerifier(Protocol):
    def verify(self, *, scope: ReconciliationImportScope, evidence: bytes) -> bool:
        """Verify broker-native signature, source identity and exact evidence scope."""


@runtime_checkable
class ImmutableEvidenceArchive(Protocol):
    def put(self, evidence: bytes) -> str:
        """Persist exact raw evidence and return its lowercase SHA-256 digest."""

    def get(self, digest: str) -> bytes:
        """Return byte-identical evidence for a previously stored digest."""


@runtime_checkable
class DurableNonceStore(Protocol):
    def consume(self, *, namespace: str, nonce: str, authorization_digest: str,
                expires_at: datetime, now: datetime) -> bool:
        """Atomically consume a one-time nonce; False means it was already used."""


def canonical_authorization_payload(
    envelope: ReconciliationAuthorizationEnvelope,
) -> bytes:
    """Canonical bytes signed by the independent authorization authority."""
    if not isinstance(envelope, ReconciliationAuthorizationEnvelope):
        raise TypeError("envelope必须为ReconciliationAuthorizationEnvelope")
    payload = {
        "environment": envelope.environment,
        "broker_source_id": envelope.broker_source_id,
        "account_id": envelope.account_id,
        "order_id": envelope.order_id,
        "evidence_digest": envelope.evidence_digest,
        "operation": envelope.operation,
        "quantity_limit": envelope.quantity_limit,
        "stream_namespace": envelope.stream_namespace,
        "stream_id": envelope.stream_id,
        "stream_epoch": envelope.stream_epoch,
        "not_before": envelope.not_before,
        "expires_at": envelope.expires_at,
        "nonce": envelope.nonce,
        "approver_ids": list(envelope.approver_ids),
        "recovery_plan_digest": envelope.recovery_plan_digest,
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def authorization_digest(envelope: ReconciliationAuthorizationEnvelope) -> str:
    return sha256(canonical_authorization_payload(envelope)).hexdigest()


def verify_authorization_signature(
    *, envelope: ReconciliationAuthorizationEnvelope,
    verifier: AuthorizationSignatureVerifier,
) -> str:
    """Return canonical digest only when the independent verifier returns True."""
    if verifier is None or not callable(getattr(verifier, "verify", None)):
        raise PermissionError("缺少独立授权签名与身份验证器")
    payload = canonical_authorization_payload(envelope)
    try:
        accepted = verifier.verify(
            canonical_payload=payload,
            signature=envelope.signature,
            approver_ids=envelope.approver_ids,
        )
    except Exception as exc:
        raise PermissionError("独立授权签名验证异常") from exc
    if accepted is not True:
        raise PermissionError("授权签名或双人身份验证失败")
    return sha256(payload).hexdigest()


def verify_broker_execution_evidence(
    *, scope: ReconciliationImportScope, evidence: bytes,
    verifier: BrokerExecutionEvidenceVerifier,
) -> str:
    """Bind broker-native evidence verification to the exact requested scope."""
    if not isinstance(scope, ReconciliationImportScope):
        raise TypeError("scope必须为ReconciliationImportScope")
    if not isinstance(evidence, bytes) or not evidence:
        raise ValueError("broker execution evidence必须为非空原始字节")
    if verifier is None or not callable(getattr(verifier, "verify", None)):
        raise PermissionError("缺少独立券商成交证据验证器")
    try:
        accepted = verifier.verify(scope=scope, evidence=evidence)
    except Exception as exc:
        raise PermissionError("券商成交证据验证异常") from exc
    if accepted is not True:
        raise PermissionError("券商成交证据身份、签名或范围验证失败")
    return sha256(evidence).hexdigest()


def _canonical_text(value: object, field: str, *, limit: int = 256) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{field}必须为规范化的非空字符串")
    return value


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field}必须为带时区datetime")
    return value.astimezone(timezone.utc)


def authorize_reconciliation_attempt(
    *, envelope: ReconciliationAuthorizationEnvelope,
    scope: ReconciliationImportScope, requested_quantity: int, now: datetime,
    verifier: AuthorizationSignatureVerifier, nonce_store: DurableNonceStore,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Validate scope, authenticate signed dual control, and consume nonce once.

    This authorizes only the structural recovery request at this boundary. It
    does not perform a ledger write, release a reservation, or unlock an account.
    """
    if not isinstance(envelope, ReconciliationAuthorizationEnvelope):
        raise TypeError("envelope必须为ReconciliationAuthorizationEnvelope")
    envelope.validate_scope(scope, requested_quantity=requested_quantity, now=now)
    digest = verify_authorization_signature(envelope=envelope, verifier=verifier)
    if nonce_store is None or not callable(getattr(nonce_store, "consume", None)):
        raise PermissionError("缺少持久化一次性nonce存储")
    namespace = f"{scope.environment}:{scope.broker_source_id}:{scope.account_id}"
    try:
        nonce_args = {
            "namespace": namespace,
            "nonce": envelope.nonce,
            "authorization_digest": digest,
            "expires_at": _parse_authorization_expiry(envelope.expires_at),
            "now": now,
        }
        if conn is None:
            consumed = nonce_store.consume(**nonce_args)
        else:
            consume_in_transaction = getattr(nonce_store, "consume_in_transaction", None)
            if not callable(consume_in_transaction):
                raise PermissionError("nonce存储不支持调用方原子事务")
            consumed = consume_in_transaction(conn, **nonce_args)
    except Exception as exc:
        raise PermissionError("授权nonce持久化消费失败，拒绝继续") from exc
    if consumed is not True:
        raise PermissionError("授权nonce已消费或发生重放")
    return digest


def _parse_authorization_expiry(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        raise ValueError("expires_at必须为带时区ISO-8601时间") from None
    return _aware_utc(parsed, "expires_at")


def archive_and_verify_broker_evidence(
    *, scope: ReconciliationImportScope, evidence: bytes,
    archive: ImmutableEvidenceArchive,
    verifier: BrokerExecutionEvidenceVerifier,
) -> str:
    """Archive byte-identical evidence, bind its digest, then verify broker trust."""
    if not isinstance(evidence, bytes) or not evidence:
        raise ValueError("broker execution evidence必须为非空原始字节")
    digest = sha256(evidence).hexdigest()
    if digest != scope.evidence_digest:
        raise PermissionError("原始券商证据摘要与授权范围不匹配")
    if archive is None or not callable(getattr(archive, "put", None)):
        raise PermissionError("缺少不可变原始证据归档")
    try:
        archived_digest = archive.put(evidence)
    except Exception as exc:
        raise PermissionError("原始券商证据归档失败，拒绝继续") from exc
    if archived_digest != digest:
        raise PermissionError("证据归档返回摘要与原始内容不匹配")
    return verify_broker_execution_evidence(
        scope=scope, evidence=evidence, verifier=verifier
    )


class SQLiteImmutableEvidenceArchive:
    """Content-addressed immutable SQLite reference archive (single host only).

    This is not WORM/object-lock storage and is not a production HA archive.
    Database operators with DDL/file access remain outside this local control.
    """

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        # Do not mutate journal mode on every process construction: concurrent
        # workers can race while reopening the same WAL database. The nonce
        # transaction uses SQLite's default rollback journal and a bounded busy
        # timeout, which is sufficient for this single-host reference store.
        with sqlite3.connect(self.database, timeout=10) as db:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("""
                CREATE TABLE IF NOT EXISTS reconciliation_evidence_archive (
                    digest TEXT PRIMARY KEY,
                    payload BLOB NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS reconciliation_archive_no_update
                BEFORE UPDATE ON reconciliation_evidence_archive
                BEGIN SELECT RAISE(ABORT, 'immutable evidence archive'); END
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS reconciliation_archive_no_delete
                BEFORE DELETE ON reconciliation_evidence_archive
                BEGIN SELECT RAISE(ABORT, 'immutable evidence archive'); END
            """)

    def put(self, evidence: bytes) -> str:
        if not isinstance(evidence, bytes) or not evidence:
            raise ValueError("evidence必须为非空原始字节")
        digest = sha256(evidence).hexdigest()
        with sqlite3.connect(self.database, timeout=10) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM reconciliation_evidence_archive WHERE digest=?",
                (digest,),
            ).fetchone()
            if row is not None:
                if bytes(row[0]) != evidence:
                    raise RuntimeError("内容寻址摘要冲突")
                db.commit()
                return digest
            db.execute(
                "INSERT INTO reconciliation_evidence_archive(digest,payload,created_at) VALUES(?,?,?)",
                (digest, sqlite3.Binary(evidence), datetime.now(timezone.utc).isoformat()),
            )
            db.commit()
        return digest

    def get(self, digest: str) -> bytes:
        if (not isinstance(digest, str) or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)):
            raise ValueError("digest必须为64位小写SHA-256十六进制摘要")
        with sqlite3.connect(self.database, timeout=10) as db:
            row = db.execute(
                "SELECT payload FROM reconciliation_evidence_archive WHERE digest=?",
                (digest,),
            ).fetchone()
        if row is None:
            raise KeyError("证据归档不存在")
        payload = bytes(row[0])
        if sha256(payload).hexdigest() != digest:
            raise RuntimeError("证据归档内容完整性校验失败")
        return payload


class SQLiteDurableNonceStore:
    """Atomic one-time nonce ledger for single-host reference/testing use."""

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        # Serialize schema creation as well as nonce writes. Multiple worker
        # processes may construct this store simultaneously after a restart.
        with sqlite3.connect(self.database, timeout=30, isolation_level=None) as db:
            db.execute("PRAGMA busy_timeout=30000")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS reconciliation_consumed_nonces (
                    namespace TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    authorization_digest TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT NOT NULL,
                    PRIMARY KEY(namespace, nonce)
                )
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS reconciliation_consumed_nonces_no_update
                BEFORE UPDATE ON reconciliation_consumed_nonces
                BEGIN SELECT RAISE(ABORT,'consumed reconciliation nonces are immutable'); END
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS reconciliation_consumed_nonces_no_delete
                BEFORE DELETE ON reconciliation_consumed_nonces
                BEGIN SELECT RAISE(ABORT,'consumed reconciliation nonces are immutable'); END
            """)
            db.commit()

    def consume_in_transaction(
        self, conn: sqlite3.Connection, *, namespace: str, nonce: str,
        authorization_digest: str, expires_at: datetime, now: datetime,
    ) -> bool:
        """Consume on the caller's active ledger transaction; never commits it.

        The connection must point at this store's database. This lets a future
        reconciliation coordinator consume authorization in the exact same
        atomic commit as its ledger writes, so a rollback does not burn a nonce.
        """
        if not isinstance(conn, sqlite3.Connection):
            raise TypeError("conn必须为sqlite3.Connection")
        if not conn.in_transaction:
            raise RuntimeError("nonce事务消费要求调用方已开启事务")
        database_rows = conn.execute("PRAGMA database_list").fetchall()
        main_path = next((row[2] for row in database_rows if row[1] == "main"), "")
        if not main_path or Path(main_path).resolve() != Path(self.database).resolve():
            raise ValueError("nonce连接必须指向当前DurableNonceStore数据库")
        _canonical_text(namespace, "namespace")
        _canonical_text(nonce, "nonce")
        if (not isinstance(authorization_digest, str) or len(authorization_digest) != 64
                or any(c not in "0123456789abcdef" for c in authorization_digest)):
            raise ValueError("authorization_digest必须为64位小写SHA-256摘要")
        expiry = _aware_utc(expires_at, "expires_at")
        instant = _aware_utc(now, "now")
        if instant >= expiry:
            raise PermissionError("授权已过期，拒绝消费nonce")
        try:
            conn.execute(
                """INSERT INTO reconciliation_consumed_nonces
                   (namespace,nonce,authorization_digest,expires_at,consumed_at)
                   VALUES(?,?,?,?,?)""",
                (namespace, nonce, authorization_digest, expiry.isoformat(), instant.isoformat()),
            )
            return True
        except sqlite3.IntegrityError:
            return False

    def consume(self, *, namespace: str, nonce: str, authorization_digest: str,
                expires_at: datetime, now: datetime) -> bool:
        try:
            with sqlite3.connect(self.database, timeout=10, isolation_level=None) as db:
                db.execute("BEGIN IMMEDIATE")
                consumed = self.consume_in_transaction(
                    db, namespace=namespace, nonce=nonce,
                    authorization_digest=authorization_digest,
                    expires_at=expires_at, now=now,
                )
                db.commit()
            return consumed
        except sqlite3.IntegrityError:
            return False

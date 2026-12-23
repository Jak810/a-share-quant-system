"""Contract tests for reconciliation trust boundaries and durable local primitives."""
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone, timedelta
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from qiyun.reconciliation_importer import (
    ReconciliationAuthorizationEnvelope,
    ReconciliationImportScope,
)
from qiyun.reconciliation_security import (
    SQLiteDurableNonceStore,
    SQLiteImmutableEvidenceArchive,
    authorization_digest,
    canonical_authorization_payload,
    authorize_reconciliation_attempt,
    archive_and_verify_broker_evidence,
    verify_authorization_signature,
    verify_broker_execution_evidence,
)


def _consume_nonce_worker(database, namespace, nonce, digest):
    store = SQLiteDurableNonceStore(database)
    return store.consume(
        namespace=namespace, nonce=nonce, authorization_digest=digest,
        expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        now=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )


def _envelope(**overrides):
    values = dict(
        environment="paper",
        broker_source_id="synthetic-broker",
        account_id="acct",
        order_id="order",
        evidence_digest="a" * 64,
        operation="IMPORT_VERIFIED_MISSING_FILL",
        quantity_limit=100,
        stream_namespace="orders",
        stream_id="stream-1",
        stream_epoch=2,
        not_before="2026-01-01T00:00:00Z",
        expires_at="2027-01-01T00:00:00Z",
        nonce="nonce-1",
        approver_ids=("alice", "bob"),
        signature=b"synthetic-signature",
    )
    values.update(overrides)
    return ReconciliationAuthorizationEnvelope(**values)


def _scope():
    return ReconciliationImportScope(
        environment="paper", broker_source_id="synthetic-broker",
        account_id="acct", order_id="order", evidence_digest="a" * 64,
        stream_namespace="orders", stream_id="stream-1", stream_epoch="2",
    )


class AcceptAuthorization:
    def verify(self, *, canonical_payload, signature, approver_ids):
        return signature == b"accepted-fixture" and approver_ids == ("alice", "bob")


class AcceptBrokerEvidence:
    def verify(self, *, scope, evidence):
        return scope.account_id == "acct" and evidence == b"broker-evidence"


class ReconciliationSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "security.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_authorization_payload_is_canonical_and_excludes_signature(self):
        first = _envelope(signature=b"sig-a")
        second = _envelope(signature=b"sig-b")
        self.assertEqual(canonical_authorization_payload(first), canonical_authorization_payload(second))
        self.assertEqual(authorization_digest(first), authorization_digest(second))

    def test_authorization_signature_requires_literal_true(self):
        class Truthy:
            def verify(self, **kwargs):
                return 1

        with self.assertRaisesRegex(PermissionError, "验证失败"):
            verify_authorization_signature(envelope=_envelope(), verifier=Truthy())

    def test_authorization_signature_exception_fails_closed(self):
        class Broken:
            def verify(self, **kwargs):
                raise RuntimeError("synthetic outage")

        with self.assertRaisesRegex(PermissionError, "验证异常"):
            verify_authorization_signature(envelope=_envelope(), verifier=Broken())

    def test_authorization_signature_verifier_receives_canonical_payload_and_two_ids(self):
        envelope = _envelope(signature=b"accepted-fixture")
        digest = verify_authorization_signature(
            envelope=envelope, verifier=AcceptAuthorization()
        )
        self.assertEqual(digest, authorization_digest(envelope))

    def test_broker_evidence_verifier_is_bound_to_scope_and_returns_digest(self):
        evidence = b"broker-evidence"
        digest = verify_broker_execution_evidence(
            scope=_scope(), evidence=evidence, verifier=AcceptBrokerEvidence()
        )
        self.assertEqual(digest, hashlib.sha256(evidence).hexdigest())

    def test_broker_evidence_verifier_rejects_truthy_and_exceptions(self):
        class Truthy:
            def verify(self, **kwargs):
                return "yes"

        class Broken:
            def verify(self, **kwargs):
                raise RuntimeError("offline")

        with self.assertRaisesRegex(PermissionError, "验证失败"):
            verify_broker_execution_evidence(scope=_scope(), evidence=b"x", verifier=Truthy())
        with self.assertRaisesRegex(PermissionError, "验证异常"):
            verify_broker_execution_evidence(scope=_scope(), evidence=b"x", verifier=Broken())

    def test_evidence_archive_is_content_addressed_persistent_and_immutable(self):
        archive = SQLiteImmutableEvidenceArchive(self.db)
        evidence = b"unaltered broker payload"
        digest = archive.put(evidence)
        self.assertEqual(digest, hashlib.sha256(evidence).hexdigest())
        self.assertEqual(archive.put(evidence), digest)
        self.assertEqual(SQLiteImmutableEvidenceArchive(self.db).get(digest), evidence)
        with sqlite3.connect(self.db) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "UPDATE reconciliation_evidence_archive SET payload=? WHERE digest=?",
                    (b"tampered", digest),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute("DELETE FROM reconciliation_evidence_archive WHERE digest=?", (digest,))

    def test_evidence_archive_rejects_missing_or_corrupt_digest(self):
        archive = SQLiteImmutableEvidenceArchive(self.db)
        with self.assertRaises(KeyError):
            archive.get("a" * 64)
        with self.assertRaises(ValueError):
            archive.put(b"")

    def test_nonce_store_survives_reconstruction_and_rejects_replay(self):
        store = SQLiteDurableNonceStore(self.db)
        args = dict(
            namespace="broker:acct", nonce="n-1", authorization_digest="b" * 64,
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        self.assertTrue(store.consume(**args))
        self.assertFalse(SQLiteDurableNonceStore(self.db).consume(**args))

    def test_nonce_can_be_consumed_inside_callers_ledger_transaction(self):
        store = SQLiteDurableNonceStore(self.db)
        args = dict(
            namespace="broker:acct", nonce="transactional-nonce",
            authorization_digest="9" * 64,
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        with sqlite3.connect(self.db, isolation_level=None) as db:
            db.execute("BEGIN IMMEDIATE")
            self.assertTrue(store.consume_in_transaction(db, **args))
            self.assertTrue(db.in_transaction)
            db.rollback()
        # A rolled-back ledger transaction must not burn its authorization nonce.
        self.assertTrue(store.consume(**args))

        committed = dict(args, nonce="committed-transactional-nonce")
        with sqlite3.connect(self.db, isolation_level=None) as db:
            db.execute("BEGIN IMMEDIATE")
            self.assertTrue(store.consume_in_transaction(db, **committed))
            db.commit()
        self.assertFalse(store.consume(**committed))

    def test_nonce_transaction_api_requires_active_transaction_and_same_database(self):
        store = SQLiteDurableNonceStore(self.db)
        args = dict(
            namespace="broker:acct", nonce="guarded-nonce",
            authorization_digest="8" * 64,
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        with sqlite3.connect(self.db, isolation_level=None) as db:
            with self.assertRaisesRegex(RuntimeError, "已开启事务"):
                store.consume_in_transaction(db, **args)
            db.execute("BEGIN IMMEDIATE")
            with tempfile.TemporaryDirectory() as other_dir:
                other_path = str(Path(other_dir) / "other.sqlite3")
                with sqlite3.connect(other_path, isolation_level=None) as other:
                    other.execute("BEGIN IMMEDIATE")
                    with self.assertRaisesRegex(ValueError, "当前DurableNonceStore数据库"):
                        store.consume_in_transaction(other, **args)
                    other.rollback()
            db.rollback()

    def test_nonce_store_rejects_padded_or_control_character_identity(self):
        store = SQLiteDurableNonceStore(self.db)
        base = dict(
            authorization_digest="7" * 64,
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        for field, value in (("namespace", " broker:acct"), ("namespace", "broker:acct\\n"),
                             ("nonce", " nonce-1"), ("nonce", "nonce-1\\x00")):
            args = dict(base, namespace="broker:acct", nonce="nonce-1")
            args[field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "规范化"):
                store.consume(**args)

    def test_nonce_store_rejects_expired_and_naive_timestamps(self):
        store = SQLiteDurableNonceStore(self.db)
        args = dict(namespace="broker:acct", nonce="n-expired",
                    authorization_digest="c" * 64,
                    expires_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    now=datetime(2026, 6, 1, tzinfo=timezone.utc))
        with self.assertRaisesRegex(PermissionError, "已过期"):
            store.consume(**args)
        args["expires_at"] = datetime(2027, 1, 1)
        with self.assertRaisesRegex(ValueError, "带时区"):
            store.consume(**args)
    def test_consumed_nonce_records_cannot_be_updated_or_deleted(self):
        store = SQLiteDurableNonceStore(self.db)
        args = dict(
            namespace="broker:acct", nonce="immutable-nonce",
            authorization_digest="e" * 64,
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            now=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        self.assertTrue(store.consume(**args))
        with sqlite3.connect(self.db) as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "UPDATE reconciliation_consumed_nonces SET authorization_digest=? WHERE namespace=? AND nonce=?",
                    ("f" * 64, args["namespace"], args["nonce"]),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "DELETE FROM reconciliation_consumed_nonces WHERE namespace=? AND nonce=?",
                    (args["namespace"], args["nonce"]),
                )


    def test_concurrent_nonce_consumption_is_exactly_once_across_processes(self):
        SQLiteDurableNonceStore(self.db)
        with ProcessPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(
                _consume_nonce_worker,
                [self.db] * 12,
                ["broker:acct"] * 12,
                ["one-race-nonce"] * 12,
                ["d" * 64] * 12,
            ))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 11)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM reconciliation_consumed_nonces").fetchone()[0],
                1,
            )


    def test_authorization_composition_consumes_nonce_once_after_scope_and_signature(self):
        envelope = _envelope(signature=b"accepted-fixture")
        store = SQLiteDurableNonceStore(self.db)
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        digest = authorize_reconciliation_attempt(
            envelope=envelope, scope=_scope(), requested_quantity=50, now=now,
            verifier=AcceptAuthorization(), nonce_store=store,
        )
        self.assertEqual(digest, authorization_digest(envelope))
        with self.assertRaisesRegex(PermissionError, "已消费或发生重放"):
            authorize_reconciliation_attempt(
                envelope=envelope, scope=_scope(), requested_quantity=50, now=now,
                verifier=AcceptAuthorization(), nonce_store=store,
            )

    def test_authorization_composition_can_consume_nonce_in_ledger_transaction(self):
        envelope = _envelope(signature=b"accepted-fixture", nonce="atomic-composition")
        store = SQLiteDurableNonceStore(self.db)
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        with sqlite3.connect(self.db, isolation_level=None) as db:
            db.execute("BEGIN IMMEDIATE")
            digest = authorize_reconciliation_attempt(
                envelope=envelope, scope=_scope(), requested_quantity=50, now=now,
                verifier=AcceptAuthorization(), nonce_store=store, conn=db,
            )
            self.assertEqual(digest, authorization_digest(envelope))
            self.assertTrue(db.in_transaction)
            db.rollback()
        # Failed ledger work rolls back authorization consumption as well.
        digest = authorize_reconciliation_attempt(
            envelope=envelope, scope=_scope(), requested_quantity=50, now=now,
            verifier=AcceptAuthorization(), nonce_store=store,
        )
        self.assertEqual(digest, authorization_digest(envelope))

    def test_scope_mismatch_does_not_consume_authorization_nonce(self):
        envelope = _envelope(signature=b"accepted-fixture")
        store = SQLiteDurableNonceStore(self.db)
        with self.assertRaisesRegex(PermissionError, "scope|不匹配"):
            authorize_reconciliation_attempt(
                envelope=envelope, scope=ReconciliationImportScope(
                    environment="paper", broker_source_id="synthetic-broker",
                    account_id="other-account", order_id="order",
                    evidence_digest="a" * 64, stream_namespace="orders",
                    stream_id="stream-1", stream_epoch="2"),
                requested_quantity=1,
                now=datetime(2026, 6, 1, tzinfo=timezone.utc),
                verifier=AcceptAuthorization(), nonce_store=store,
            )
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM reconciliation_consumed_nonces"
            ).fetchone()[0], 0)

    def test_raw_evidence_is_archived_and_verified_against_scope_digest(self):
        evidence = b"broker-evidence"
        digest = hashlib.sha256(evidence).hexdigest()
        scope = ReconciliationImportScope(
            environment="paper", broker_source_id="synthetic-broker",
            account_id="acct", order_id="order", evidence_digest=digest,
            stream_namespace="orders", stream_id="stream-1", stream_epoch="2")
        archive = SQLiteImmutableEvidenceArchive(self.db)
        self.assertEqual(
            archive_and_verify_broker_evidence(
                scope=scope, evidence=evidence, archive=archive,
                verifier=AcceptBrokerEvidence()),
            digest,
        )
        self.assertEqual(archive.get(digest), evidence)

    def test_raw_evidence_digest_mismatch_is_rejected_before_archive(self):
        archive = SQLiteImmutableEvidenceArchive(self.db)
        with self.assertRaisesRegex(PermissionError, "摘要与授权范围不匹配"):
            archive_and_verify_broker_evidence(
                scope=_scope(), evidence=b"not-the-authorized-evidence",
                archive=archive, verifier=AcceptBrokerEvidence())
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM reconciliation_evidence_archive"
            ).fetchone()[0], 0)


    def test_evidence_archive_detects_out_of_band_database_tampering(self):
        archive = SQLiteImmutableEvidenceArchive(self.db)
        evidence = b"original broker evidence"
        digest = archive.put(evidence)
        # Simulate a database operator or offline file-level attacker who can
        # bypass the local immutability triggers. The content-addressed read
        # must still detect that the stored bytes no longer match the digest.
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TRIGGER reconciliation_archive_no_update")
            db.execute(
                "UPDATE reconciliation_evidence_archive SET payload=? WHERE digest=?",
                (b"tampered evidence", digest),
            )
        with self.assertRaisesRegex(RuntimeError, "完整性校验失败"):
            archive.get(digest)


if __name__ == "__main__":
    unittest.main()

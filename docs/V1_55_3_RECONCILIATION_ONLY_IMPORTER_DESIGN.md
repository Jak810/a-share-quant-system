# V1.55.3 Reconciliation-Only Importer — Technical Design Gate

Status: **design specification only; implementation is not enabled**  
Release impact: no change to the current PAPER/research-only release gate. This document does not authorize broker connectivity, live orders, account unlock, or manual ledger repair.

## 1. Purpose and threat model

The current `UnifiedFillCoordinator.post_fill()` deliberately rejects writes while an account reconciliation lock is active. This is correct for ordinary trading traffic. It also means that a genuine broker execution discovered after a mismatch cannot currently be imported through the normal path.

The missing capability is a separately authorized, narrowly scoped reconciliation workflow. Its sole permitted effect is to append verified, previously unposted broker executions to the local books for one named account and order. It must not restore order admission, amend/cancel orders, release reservations, change the reconciliation lock, or accept caller-asserted fills.

Threats include forged broker reports, replayed authorization, replayed execution, stale stream epochs, cross-account/order substitution, TOCTOU races, duplicate execution IDs, conflicting sequence reuse, partial ledger writes, process crashes, and attempts to use the recovery path as a general-purpose lock bypass.

## 2. Trust boundaries — all required

The implementation must not be enabled unless every dependency below is independently provisioned and tested:

1. **Broker execution evidence verifier** — verifies broker-native signatures/attestations against a broker/account/environment-bound key identity and validates the canonical payload.
2. **Reconciliation authorization verifier** — verifies a separately signed approval issued by an authorized reconciliation authority, not by the calling process or ordinary strategy runtime.
3. **Stream/epoch authority** — verifies stream namespace, stream ID, epoch/reset evidence, and sequence semantics from the broker protocol. A caller-provided epoch string is not proof.
4. **Immutable evidence archive** — retains original broker payload bytes, signature/attestation, key version, digest, receive metadata, and authorization envelope with tamper-evident retention.
5. **Atomic transaction coordinator** — owns all writes to execution evidence, lifecycle, budget, accounting, and audit books in one supported transaction boundary.
6. **Independent dual-control identity service** — enforces distinct operator and approver identities and role separation. A boolean `approved=true` or caller-supplied user name is insufficient.

Missing, unavailable, expired, revoked, or inconsistent dependencies cause fail-closed rejection with no ledger mutation.

## 3. Authorization envelope

The canonical signed authorization must bind at least:

- authorization ID and unique nonce;
- exact environment and broker/source identity;
- account ID and local order ID;
- exact ordered set of execution evidence SHA-256 digests (not merely a broad time range);
- permitted operation: `IMPORT_MISSING_EXECUTIONS_ONLY`;
- maximum total quantity and maximum number of executions;
- stream namespace, stream ID and epoch ID / verified epoch evidence digest;
- issue time, expiry time, policy ID/version and approval identities;
- explicit prohibition on order admission, amend, cancel, reservation release, lock clearing, and arbitrary state transitions.

The verifier must validate the approval signature, signer roles, separation of duties, policy version, expiry, revocation status, exact scope, quantity ceiling, and evidence digest set. The authorization is consumed once inside the same database transaction that commits the imported fills. Reuse, changed scope, changed digest set, or nonce collision rejects the entire request.

Authorization must not be represented as a public boolean/flag on `post_fill()`. The reconciliation API must be a separate service surface and must not expose a generic `allow_locked`, `force`, or equivalent parameter.

## 4. Evidence and quantity validation

For every proposed execution, before mutation:

- verify the raw broker payload signature/attestation and source identity;
- bind environment, broker, account, local/client/broker order IDs, instrument, side and original order quantity to independently stored order-submission evidence;
- bind execution ID, price, quantity, fees, event time, stream namespace, stream ID, epoch and sequence;
- verify the execution digest exactly matches the authorization's digest set;
- reject duplicate execution identity, duplicate nonce, duplicate sequence, conflicting payload under an existing identity, stale epoch, stale sequence, or unsupported stream reset;
- prove the execution is not already present in any local evidence/ledger table;
- sum the proposed execution quantities and prove the resulting cumulative quantity is monotonic, does not exceed original order quantity, and exactly matches the independently verified broker cumulative watermark;
- reject any unexplained difference between broker evidence and local ledger.

A cumulative quantity snapshot is not an execution. The importer may only post individually authenticated execution records; it must never synthesize a fill from a snapshot or overwrite an order's cumulative quantity.

## 5. Transaction protocol

The intended algorithm is one serializable/strongly serialized transaction on the authoritative ledger store. The current SQLite implementation is single-host only; it does not satisfy a distributed or multi-host production requirement.

1. Verify cryptographic evidence and authorization outside the write transaction, producing immutable canonical objects and digests. Recheck expiry, key revocation and authorization validity inside the transaction where supported.
2. Begin the strongest supported write transaction and acquire the account/order serialization fence.
3. Re-read the account lock, order, original submission binding, current lifecycle fills, execution identities, stream high-water marks, epoch state, reservations, budget ledgers, cash, positions/lots and fees.
4. Require the account reconciliation lock to be active for the expected incident. Require the exact lock version/reason digest captured by the authorization; if it changed, abort.
5. Atomically consume the authorization nonce with a uniqueness constraint. A prior identical successful request may return its stored result idempotently; any changed payload under the same authorization ID/nonce is a hard conflict.
6. Revalidate every execution against current database state, current sequence/epoch high-water marks, exact order binding, local cumulative quantity, quantity ceilings, and evidence digest set.
7. Insert immutable raw evidence references and execution evidence; append lifecycle fills; update cash, positions/lots, fees, reservation committed/remaining amounts and every applicable budget tier using the same domain calculations as normal fill posting. Do not release the reservation or expand available risk.
8. Insert the immutable reconciliation import commit, per-fill idempotency records, stream high-water/epoch evidence and append-only audit events, all bound to the authorization digest and evidence digests.
9. Re-run the complete account-ledger invariants inside the transaction. Require exact equality across lifecycle, budget, accounting, unified commit and execution evidence books.
10. Commit. The account reconciliation lock MUST remain active. Order admission remains blocked.
11. Require a separate independent full-account reconciliation and dual-control unlock workflow before reopening. That unlock workflow is a distinct capability and is not part of this importer.

Any exception or mismatch rolls back every ledger/evidence mutation and leaves the account lock active. If a cryptographic service or evidence archive is unavailable, do not fall back to a caller-provided value.

## 6. Idempotency and storage constraints

The eventual schema must enforce uniqueness at the database layer, not only in Python:

- authorization ID and authorization nonce;
- (environment, broker, account, stream namespace, stream ID, epoch, execution ID);
- (environment, broker, account, stream namespace, stream ID, epoch, sequence);
- imported fill ID and immutable import commit ID;
- one authorization-to-evidence-digest binding per imported execution.

The design must distinguish an exact retry of a committed request from a conflicting replay. An exact retry returns the original immutable result and performs no new writes. A changed payload, changed authorization scope, or changed evidence digest under a reused identity is rejected and escalated.

Epoch changes require broker-protocol-defined reset evidence and independent verification. Never reset a high-water mark because a sequence number decreased or because an operator requests it.

## 7. Mandatory negative and fault-injection tests

Before any enablement, tests must prove:

- absent broker verifier, authorization verifier, epoch authority, immutable archive, transaction coordinator or dual-control identity service => no writes;
- invalid/revoked signature, wrong environment, account, order, instrument, side or quantity => no writes;
- authorization expired, revoked, wrong operation, wrong order/account, changed digest set, exceeded quantity/count, or signer-role conflict => no writes;
- authorization nonce replay and concurrent double-consumption => at most one commit;
- execution replay, duplicate ID, duplicate sequence, conflicting payload, stale epoch, stale sequence or unproven reset => no writes;
- already-posted execution is not posted twice;
- incomplete evidence set or cumulative quantity mismatch => no writes and lock remains;
- transaction failure injected after each individual ledger write => all writes roll back and lock remains;
- process crash before commit => no partial books; crash after commit => exact retry returns original result;
- concurrent ordinary fill, cancel, terminal report, second importer and unlock attempts serialize without duplicate posting or premature unlock;
- after successful import, cash, positions/lots, fees, lifecycle fills, execution evidence, unified commits, reservations and all budget tiers reconcile exactly;
- successful import never clears the reconciliation lock and never permits new order admission;
- only the separate dual-control full-account unlock workflow can reopen the account.

## 8. Explicit implementation blockers

The repository currently has a PAPER/reference verifier-injection pattern and SQLite single-host transactions. It does not establish a production broker key hierarchy, broker-native stream/epoch protocol, independently administered authorization service, immutable external evidence archive, KMS/HSM-backed identity lifecycle, multi-host serialization, or production dual-control service.

Therefore this specification is a design gate, not an implementation claim. The next implementation step is to build testable interfaces and negative tests behind a permanently disabled feature gate, using synthetic fixtures only. The feature must remain unavailable in production until real broker protocol documentation, sandbox credentials, trust roots, independent security review and fault-injection acceptance exist.

# V1.55.3 UNKNOWN Order Recovery Protocol

Status: **design contract / not implemented as a production recovery path**  
Scope: paper/reference order lifecycle only. This document does not authorize broker connectivity, live orders, automatic account unlock, or capital deployment.

## 1. Safety invariant

An order in `UNKNOWN` is an unresolved external-side-effect state. It freezes the remaining reservation and blocks new risk for the account through the central order-admission check. It MUST NOT be changed to `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `CANCELLED`, `REJECTED`, or `FILLED` merely because a caller supplies an order identifier or status string.

A broker snapshot is evidence, not a command. Recovery is permitted only after source identity/authenticity, order identity, sequence freshness, cumulative execution, and all local ledgers have been reconciled.

## 2. Required authenticated snapshot envelope

A future adapter must canonicalize and authenticate at least:

- broker/source identity and independently provisioned key identity/version;
- a stable sequence namespace identifier (the current adapter contract maps this to `source_id`);
- account identity, local order ID, client order ID, broker order ID, instrument, side and original order quantity;
- broker-reported state and broker-reported cumulative filled quantity and remaining quantity;
- broker status stream namespace/stream ID and sequence number;
- separate execution/fill stream namespace and sequence watermark, if supplied;
- broker event time, receive time, nonce, payload digest, signature/attestation;
- protocol/schema version and adapter version.

The signature must cover the complete canonical envelope. The verifier must bind the signing identity to the specific broker, account and permitted environment. A syntactically valid digest or a test verifier is not a production trust root.

## 3. Identity and quantity invariants

Before any mutation, the coordinator must prove exact binding to the existing local order:

1. account, local order, client order, broker order, instrument, side and original quantity all match independently recorded order-submission evidence;
2. cumulative filled quantity is monotonic and between local posted fills and original order quantity;
3. reported remaining quantity equals original quantity minus broker cumulative filled quantity;
4. no fill is silently inferred from a status snapshot.

If broker cumulative filled quantity exceeds local posted quantity, the coordinator must obtain and verify the missing execution reports and post them through the unified fill coordinator. It must not simply overwrite `filled_quantity` or accounting balances. If the broker reports less than locally posted fills, the account is locked and recovery aborts.

## 4. Sequence domains and replay protection

Sequence numbers are meaningful only inside their documented namespace. The adapter must declare whether order-status and execution reports share one monotonic sequence domain.

- If the broker guarantees one shared monotonic stream per account/source, a single cross-event fence may be used for that declared domain.
- If order-status and execution events use independent streams, persist independent high-water marks keyed by source, account, stream namespace and stream ID. Never compare unrelated counters.
- Reject stale sequence numbers, conflicting reuse of a sequence, nonce replay, changed payload under a reused event identity, and snapshots older than the configured freshness window.
- A missing sequence guarantee is a fail-closed condition, not permission to assume a shared counter.

The V1.55.3 reference implementation compares fill and terminal sequences only when their `source_id` values are equal. Adapters must therefore make `source_id` stream-specific when the broker has independent counters. This is now covered by a regression test. Production still requires a first-class stream registry, reset/epoch semantics and protocol verification.

## 5. Permitted state reconciliation

A future implementation may consider these outcomes only after all evidence and ledger checks pass:

| Authenticated broker snapshot | Required local outcome |
| --- | --- |
| Accepted / working, no additional fills | Restore to ACKNOWLEDGED only if local state and broker identity are consistent; retain the reservation. |
| Partially filled / working | First import missing verified fills atomically; then PARTIALLY_FILLED; retain only the correctly recomputed remaining reservation. |
| Fully filled | Import and reconcile every missing fill through unified fill posting; terminal FILLED only when quantities and accounting reconcile. |
| Cancelled / rejected | Require terminal authority and exact cumulative-fill reconciliation; release only the genuinely unfilled reservation. |
| Unknown, pending, contradictory, expired or incomplete | Remain UNKNOWN; preserve frozen reservation; no new risk. |

A snapshot that reports an active order does not itself authorize a new order, cancel, replace, or budget release.

## 6. Atomicity and locks

All accepted changes must occur under one serialized transaction/coordinator and cover:

- immutable authenticated snapshot evidence and replay/sequence state;
- order lifecycle state and cumulative quantity;
- imported fill evidence and unified fill commit records;
- cash, positions, lots, fees and realized/unrealized accounting inputs;
- reservation remaining/committed amounts and every applicable budget tier;
- append-only lifecycle and reconciliation audit events.

Any discrepancy, verifier exception, missing ledger, partial write, sequence conflict, or unavailable transaction boundary aborts the recovery and locks the account. An existing reconciliation lock is a hard write barrier for the normal fill coordinator and all terminal-release paths. The current implementation therefore cannot automatically ingest a missing fill after a cumulative-fill mismatch has already raised that lock. This is an intentional fail-closed barrier, but it creates a recovery dead-end until a separately authorized reconciliation-only posting path exists. The recovery procedure must not clear the lock as a shortcut.

A future reconciliation-only importer must be a distinct, narrowly permissioned workflow—not a flag that ordinary order processing can set. It must:
- require independently authenticated broker fill evidence and a separate reconciliation authorization bound to the account, order, exact evidence digest, and permitted operation;
- remain unable to admit new orders, amend/cancel orders, or release reservations while the account is locked;
- post only the verified missing execution(s), with cash, positions/lots, fees, lifecycle fills, execution evidence and budget ledgers updated atomically and idempotently;
- preserve the account reconciliation lock after posting, until independent full-account reconciliation and dual-control unlock succeeds;
- reject any discrepancy, incomplete evidence, stale stream epoch, duplicate/conflicting execution identity, or verifier failure without changing books.

The current V1.55.3 code does not implement this restricted importer. Its ordinary fill coordinator correctly rejects writes while the reconciliation lock is active. A dedicated regression test now makes this limitation explicit. Until the restricted path and its authorization model exist, operators must use a documented out-of-band reconciliation process; the system must not claim automatic UNKNOWN recovery.

## 7. Concurrency and crash recovery

The production coordinator must provide durable idempotency across process restarts and multiple workers. It must serialize competing fill, status, cancel and terminal events; enforce uniqueness for broker event identity and nonce; and recover from a crash without double-posting fills or releasing reservations twice.

The current SQLite implementation is a single-host reference design. It does not establish distributed transactions, multi-host fencing, or broker-side exactly-once delivery.

## 8. Required verification suite before enabling the path

Tests must cover at least:

- valid active snapshot restores only the intended order state and keeps budget reserved;
- valid partial-fill snapshot imports missing fills exactly once and reconciles cash/positions/budget;
- cumulative fill below local ledger locks and makes no state/budget mutation;
- cumulative fill above local ledger without complete fill evidence remains UNKNOWN;
- mismatched account/order/client/broker IDs or instrument/side/quantity fail closed;
- stale status stream sequence and stale execution stream sequence independently fail closed;
- unrelated stream sequence numbers are never compared;
- nonce replay and same-sequence/different-payload conflict lock the account;
- expired/future timestamps, invalid signature, verifier exception and key revocation fail closed;
- existing account reconciliation lock blocks all recovery writes, including ordinary fill ingestion for an UNKNOWN order; regression coverage: `test_reconciliation_lock_blocks_normal_fill_ingestion` and `test_reconciliation_lock_blocks_fill_recovery_for_unknown_order`;
- simultaneous fill/status/cancel workers and process crash/restart cannot double-post or release twice;
- audit proves every state and budget mutation is bound to the exact authenticated evidence digest.

## 9. Current implementation status

Implemented today:
- UNKNOWN freezes the remaining reservation;
- central risk-controlled order admission rejects new orders while an account has an UNKNOWN order;
- independently verified fill reports may be ingested while the account is not reconciliation-locked; once a mismatch raises the account lock, normal fill ingestion is blocked pending the not-yet-implemented reconciliation-only importer;
- authenticated terminal reports can reconcile only when cumulative fills exactly match local posted fills;
- account reconciliation locks block terminal budget release.

Not implemented:
- authenticated nonterminal broker order snapshots;
- broker order ID/submission acknowledgement binding in a production trust store;
- stream-scoped durable sequence high-water marks;
- automatic missing-fill retrieval and atomic multi-ledger recovery;
- production KMS/HSM identities, key rotation/revocation and independently administered verifier;
- distributed/multi-host transaction and crash-recovery guarantees.

**Release gate:** keep this capability disabled and keep the release PR in review-only state until the missing components and the full verification suite are implemented against an actual broker protocol in an isolated sandbox. No production/live-trading claim is made by this document.


## 10. Legacy acknowledgement API boundary

`OrderLifecycleLedger.acknowledge()` is a PAPER lifecycle simulator transition from `CREATED` only. Its caller-supplied acknowledgement identifier is not broker evidence and must never be used by a production broker adapter. In particular, it cannot transition an `UNKNOWN` order; the regression test `test_unknown_order_cannot_be_acknowledged_by_legacy_paper_ack_api` asserts that UNKNOWN state and its full remaining reservation stay frozen. A production acknowledgement path requires the authenticated snapshot protocol above.

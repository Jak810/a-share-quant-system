# V1.55.3 Terminal Report and Reconciliation Boundary Test Matrix

Status: **engineering regression coverage; synthetic test identities only**  
Scope: PAPER/reference implementation. This document does not authorize production broker connectivity, live trading, importer activation, or account unlock.

## 1. Terminal-report replay and sequence fencing

The current regression suite exercises these invariants:

| Scenario | Expected invariant |
|---|---|
| Exact terminal report replay | One authoritative report, one terminal event, one budget-release event |
| Same source sequence, changed terminal status | Account is locked; original terminal state and committed ledger remain unchanged |
| Same nonce, later source sequence | Account is locked; nonce replay does not create a second report or release |
| Terminal report sequence older than execution stream high-water mark | Reject and lock; order and reservation remain unchanged |
| Concurrent exact terminal report | Both callers may receive the same idempotent result; only one report and one budget release |
| Concurrent conflicting terminal reports | One report may win serialization; conflict locks the account; no second release |
| Concurrent nonce replay across distinct source sequences | One report may commit; the replay locks the account; no second report or budget release |
| Concurrent fill and authoritative cancel report | One serialized outcome may win; a later contradictory report/fill locks the account; books remain internally consistent |
| Concurrent acknowledgement and UNKNOWN transition | UNKNOWN wins/fences the order; reservation remains frozen and exactly one freeze event is recorded |
| Terminal report contradicting an already FILLED/CANCELLED/REJECTED local order | Persist a reconciliation lock and append a conflict event rather than silently discarding the broker contradiction |

All verifiers in these tests are synthetic fixtures. They are not broker keys, production identity providers, or evidence of a real broker protocol.

## 2. Execution-report evidence canonicalization

The execution-report evidence contract additionally verifies:
- timestamps with different timezone offsets but the same instant produce the same canonical UTC digest;
- persisted execution evidence timestamps are normalized to UTC;
- verifier acceptance requires the literal boolean `True` (truthy integers/objects are rejected);
- verifier exceptions fail closed;
- naive execution timestamps are rejected before invoking the verifier;
- execution source identity must be independently authorized for the exact account before signature verification; signature-only verifier objects fail closed;
- source ID, broker execution ID, source sequence and nonce are persisted under account/source uniqueness constraints.

These tests validate canonicalization and the injected verifier boundary only. Synthetic verifiers do not establish broker identity, signature trust roots, or production evidence authenticity.

## 3. Transaction fault injection

The terminal-report posting transaction is tested with failures injected at two separate write points:

1. Final append-only lifecycle audit event, after the budget and report mutations have been attempted.
2. Budget reservation-release event, after earlier budget/reservation writes have been attempted.

For each injected failure, assertions require rollback of:
- order terminal status;
- reservation status and remaining amount;
- account, asset, and strategy reserved budget;
- authoritative terminal report row;
- budget release event;
- terminal lifecycle event.

These tests validate the local SQLite transaction boundary only. They do not prove distributed transaction semantics, multi-host serialization, or crash recovery on a production database.

The unified fill transaction is also fault-injected at two late evidence writes:
3. Broker execution-report evidence insertion, after cash, position, budget, order, fill, nonce and commit-record mutations have been attempted.
4. Post-fill portfolio-risk evidence insertion, after the execution-report evidence row has also been attempted.

Both cases require a complete rollback: no cash or position change, no committed reservation or released budget, no order fill quantity/status change, no fill/commit/evidence rows, no consumed snapshot nonce, and no unified-fill budget event. These are local SQLite rollback tests, not proof of broker authenticity or distributed atomicity.

## 4. Reconciliation authorization envelope — structural checks only

The disabled reconciliation importer scaffold has tests for:
- exact environment, broker, account, order, evidence digest and stream binding;
- canonical nonnegative stream epoch representation;
- quantity ceiling and positive integer validation;
- timezone-aware authorization window and expiry;
- distinct approver identifier shape;
- immutable envelope fields;
- rejection of repeated import attempts and any attempt to enable the incomplete importer.

The envelope validator is not a cryptographic verifier. It does not authenticate the signature, establish approver identity, consume a nonce in durable storage, validate broker epoch authority, or authorize a ledger write. The importer remains permanently disabled in this release and rejects every import and unlock attempt.

## 4. Reconciliation trust-boundary contracts — not an enabled importer

The repository now defines separate interfaces for:
- independent authorization-signature verification over canonical, signature-excluded envelope bytes, including both approver IDs;
- independent broker evidence verification bound to the exact environment/broker/account/order/evidence/stream scope;
- durable one-time nonce consumption, with a SQLite single-host reference implementation and a multi-process replay race test;
- content-addressed raw evidence archival with a SQLite single-host immutable-trigger reference implementation;
- composed scope validation, signature verification and nonce consumption, with duplicate authorization replay rejected.

These are contract primitives and local reference adapters only. They are not KMS/HSM trust roots, an authenticated identity provider, broker-native cryptography, WORM/object-lock storage, or multi-host consensus. The importer remains disabled and does not invoke these interfaces to post a fill or unlock an account.

## 5. Crash recovery and multi-process serialization

- Concurrent acknowledgement racing UNKNOWN is tested; UNKNOWN must freeze the reservation and create one freeze event.
- A process is terminated with an IMMEDIATE multi-ledger SQLite transaction open before COMMIT; after restart, order, reservation, budget and accounting books must all reflect the pre-transaction state.
- These tests demonstrate local SQLite transaction recovery and selected process races only. They do not prove host-loss recovery, network partition safety, distributed leader fencing or production database HA.

## 6. Remaining acceptance gates

Before production use, separate implementation and independent acceptance are still required for:
- broker-native signed evidence and production trust roots;
- authenticated dual-control identity and KMS/HSM-backed signed authorization;
- production nonce persistence/revocation service and independently governed source registry;
- immutable WORM raw-evidence archive;
- broker-defined stream epoch/reset protocol;
- production database serialization, multi-host fencing and crash recovery;
- G-013 to G-016 production infrastructure controls documented in V1_55_3_PRODUCTION_INFRASTRUCTURE_READINESS.md, provisioned and independently accepted;
- atomic reconciliation across order, execution, cash, positions/lots, fees, reservation and every budget tier;
- independent full-account reconciliation and separately governed unlock;
- production security review, operational drills and independent acceptance.

A passing CI run means the repository regression suite passed. It does not close any of the production acceptance gates above.

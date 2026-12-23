# V1.55.3 Cross-Stream Broker Sequence Fence

## Purpose

Prevent a stale broker execution report or terminal cancel/reject report from being accepted merely because the two report classes were checked in separate sequence histories.

## Contract

The current implementation scopes sequence numbers by `(source_id, account_id)`. For correctness, `source_id` MUST identify the actual sequence namespace, not merely the broker brand or API vendor. Examples include `broker-X/order-status/v1` and `broker-X/execution/v1` when those feeds have independent counters.

If the broker explicitly guarantees one shared monotonic sequence across order, execution, and terminal-status messages, the adapter may deliberately use the same `source_id` for those message classes. A newly accepted report must then have a sequence strictly greater than every previously accepted report in that shared namespace and account.

If the broker uses independent sequence domains, the adapter MUST assign distinct stable `source_id` values to those domains. The existing SQL fences already scope comparisons by `source_id`, so distinct namespaces are not compared. Do not use one generic broker-wide `source_id` for independent streams. This is a protocol-dependent adapter contract, not a universal property of all brokers. Sequence reset, reconnect, session rollover and replay semantics must also be documented and tested before production.

## Enforcement

- `UnifiedFillCoordinator.post_fill` checks the maximum sequence across immutable execution evidence and immutable terminal-report evidence for the same `(source_id, account_id)` while holding the shared SQLite `BEGIN IMMEDIATE` write transaction.
- `OrderLifecycleLedger.apply_authoritative_terminal_report` checks the same scoped cross-table history while holding its write transaction.
- Independent streams MUST use distinct `source_id` namespaces; shared streams MUST intentionally use the same namespace.
- A stale or non-monotonic report is rejected, an account reconciliation lock is written, and no fill posting or reservation release is committed.
- Existing duplicate/idempotency checks remain in place; the cross-stream sequence fence does not replace signature verification, source identity verification, payload binding, cumulative-fill reconciliation, or atomic ledger posting.

## Stream registry and reset/epoch protocol (production prerequisite)

The current `source_id` naming convention is not a durable stream registry. A production adapter must persist an explicit stream identity and epoch before it can safely accept sequence resets.

Minimum durable state (logical schema; not implemented in V1.55.3):

- `broker_stream_state`: account ID, authenticated broker identity/key version, environment, source namespace, broker stream ID, active epoch ID, last accepted sequence, last accepted event digest, stream status and update time. Enforce one active epoch for each authenticated `(account, environment, namespace, stream_id)`.
- `broker_stream_epochs`: immutable epoch ID, predecessor epoch ID, authenticated session/reset evidence digest, verifier key identity/version, effective time, creation time and closure state.
- `broker_stream_events`: immutable accepted/quarantined event identity, epoch ID, sequence, nonce, canonical payload digest, verification result and disposition. Enforce uniqueness within the authenticated stream epoch for sequence and nonce.

Acceptance rules:

1. A report is compared only with the high-water mark for its exact authenticated account, environment, namespace, stream ID and epoch.
2. Within one epoch, sequence must increase strictly. Duplicate identical event delivery is idempotent; conflicting sequence/nonce reuse locks the account.
3. A lower sequence is never interpreted as a reset. It is rejected and quarantined unless a separate authenticated session-establishment/reset event proves a new epoch.
4. An epoch transition must be signed by a provisioned broker trust identity and bind the account, environment, stream ID, old epoch, new epoch, protocol version, effective time and reset reason. A caller-provided epoch string or local reconnect timestamp is not evidence.
5. The transition is serialized with event ingestion. The old epoch is closed permanently; delayed reports from it remain attributable to that epoch and cannot be relabelled into the new epoch.
6. A missing, revoked, ambiguous or unverifiable reset proof leaves the stream/account locked for reconciliation. No high-water mark is lowered and no reservation is released.
7. Key rotation and stream reset are separate events: key rotation must preserve the stream epoch unless the broker protocol explicitly couples them and authenticates that coupling.

The adapter must document broker-specific guarantees for reconnect, replay windows, session rollover, sequence wraparound, failover and concurrent sessions. If the broker cannot provide authenticated epoch/reset evidence, the safe policy is to keep the affected stream disabled and reconcile out of band. These rules are design requirements only; the current V1.55.3 code has no production stream registry or epoch-transition implementation.

## Account reconciliation lock barrier

An account already marked as reconciliation-locked is a hard write barrier for terminal reports. Even a report that passes the injected signature verifier cannot release the order's remaining reservation while an unrelated discrepancy, replay conflict, or sequence rollback remains unresolved. The terminal-report transaction checks the lock after acquiring its SQLite write transaction and fails closed without changing the order, reservation, budget totals, or report evidence.

This does not create an unlock path. Account unlock remains a separately governed operation requiring independent evidence and dual control.

## Regression coverage

Four regression cases cover both same-stream directions and independent namespaces:

1. A terminal cancel report with a lower sequence than a previously accepted fill report in the SAME declared stream must not release the remaining reservation.
2. A fill report with a lower sequence than a previously accepted terminal report in the SAME declared stream must not post cash, position, or budget changes.
3. A low sequence in an independent order-status namespace must not be rejected merely because an execution namespace has a much higher counter.
4. A low sequence in an independent execution namespace must not be rejected merely because an order-status namespace has a much higher counter.

These namespace tests prove only that unrelated counters are not compared. They do not authenticate the broker's stream identity or establish sequence reset/epoch semantics.

## Limitations and release gate

- The injected verifier remains the trust boundary. Test verifiers are not production trust roots.
- SQLite transactions provide a single-host reference boundary, not multi-host consensus or broker-side exactly-once delivery.
- Sequence scope and reset/reconnect semantics must be verified against the selected broker protocol.
- Production rollout still requires authenticated broker identities, signed source evidence, durable sequence checkpointing, restart/recovery tests, multi-host coordination, independent audit, and broker sandbox acceptance.
- This change does not authorize live trading and does not resolve the broader G-001/G-002/G-003/G-024 production gaps.

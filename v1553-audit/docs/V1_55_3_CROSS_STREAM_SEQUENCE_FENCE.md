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

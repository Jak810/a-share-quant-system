# V1.55.3 Cross-Stream Broker Sequence Fence

## Purpose

Prevent a stale broker execution report or terminal cancel/reject report from being accepted merely because the two report classes were checked in separate sequence histories.

## Contract

The current reference implementation treats the broker sequence namespace as monotonic within each pair:

- broker/source identity (`source_id`)
- trading account (`account_id`)

Under that contract, execution-fill reports and terminal cancel/reject reports share one sequence stream. A newly accepted report must have a sequence strictly greater than every previously accepted report for the same source and account, regardless of report class.

This is an adapter contract, not a universal property of all brokers. Before enabling a real broker adapter, confirm from the broker's authoritative protocol whether its sequence is global across order, execution, and terminal-status messages, or whether distinct stream identifiers / sequence domains are used. If sequence domains are separate, persist the explicit stream identifier and fence each domain correctly; do not compare unrelated counters.

## Enforcement

- `UnifiedFillCoordinator.post_fill` checks the maximum sequence across immutable execution evidence and immutable terminal-report evidence while holding the shared SQLite `BEGIN IMMEDIATE` write transaction.
- `OrderLifecycleLedger.apply_authoritative_terminal_report` checks the same cross-table history while holding its write transaction.
- A stale or non-monotonic report is rejected, an account reconciliation lock is written, and no fill posting or reservation release is committed.
- Existing duplicate/idempotency checks remain in place; the cross-stream sequence fence does not replace signature verification, source identity verification, payload binding, cumulative-fill reconciliation, or atomic ledger posting.

## Account reconciliation lock barrier

An account already marked as reconciliation-locked is a hard write barrier for terminal reports. Even a report that passes the injected signature verifier cannot release the order's remaining reservation while an unrelated discrepancy, replay conflict, or sequence rollback remains unresolved. The terminal-report transaction checks the lock after acquiring its SQLite write transaction and fails closed without changing the order, reservation, budget totals, or report evidence.

This does not create an unlock path. Account unlock remains a separately governed operation requiring independent evidence and dual control.

## Regression coverage

Two regression tests cover both directions:

1. A terminal cancel report with a lower sequence than a previously accepted fill report must not release the remaining reservation.
2. A fill report with a lower sequence than a previously accepted terminal report must not post cash, position, or budget changes.

## Limitations and release gate

- The injected verifier remains the trust boundary. Test verifiers are not production trust roots.
- SQLite transactions provide a single-host reference boundary, not multi-host consensus or broker-side exactly-once delivery.
- Sequence scope and reset/reconnect semantics must be verified against the selected broker protocol.
- Production rollout still requires authenticated broker identities, signed source evidence, durable sequence checkpointing, restart/recovery tests, multi-host coordination, independent audit, and broker sandbox acceptance.
- This change does not authorize live trading and does not resolve the broader G-001/G-002/G-003/G-024 production gaps.

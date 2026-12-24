# PAPER Cash Movement and Corporate-Action Ledger Design

**Status:** design proposal only — not implemented, not accepted for production, and not an authorization to post account adjustments.

## 1. Scope and non-goals

This design closes a known gap in the current PAPER accounting model: cash and positions can currently be reconstructed from account opening plus unified fills, but external deposits/withdrawals and issuer/exchange corporate actions are not represented as first-class governed events.

The first implementation must remain PAPER-only. It must not connect to a broker, import unverified balances, settle tax, infer missing corporate actions, or unlock reconciliation quarantine. Live trading and the recovery importer remain disabled.

In scope:
- externally evidenced cash deposits and withdrawals;
- cash dividends and dividend reversals/corrections;
- stock splits and reverse splits;
- bonus shares / stock dividends;
- rights issues and rights subscription cash;
- merger/conversion and delisting cash settlement, only after instrument-master and source-evidence support is available.

Out of scope for the first implementation:
- tax-lot tax calculation, withholding-tax advice, and jurisdiction-specific tax reporting;
- automatic corporate-action prediction;
- discretionary manual balance edits;
- fractional-share treatment without an explicit issuer/broker cash-in-lieu rule;
- cross-host/distributed atomicity.

## 2. Event envelope and immutable identity

Every non-fill accounting event must have a canonical envelope containing:
- `event_id` (UUID), `account_id`, `event_type`, `source_id`, `source_event_id`;
- `instrument` where relevant, `currency`, `effective_at`, `record_date`, `payable_date` where applicable;
- `quantity_delta`, `cash_delta`, `unit_cost_adjustment` or a typed action ratio as applicable;
- `source_sequence`, `source_payload_sha256`, `canonical_payload_sha256`;
- exact source payload bytes (or an immutable content-addressed reference), source signature envelope and verification receipt where available;
- `created_at`, actor identity, and approval receipt references.

Idempotency is unique on the source namespace and source event identity, not on a caller-selected local event UUID alone. Re-delivery of the exact same canonical event is idempotent; the same source identity with different payload bytes is a hard conflict. Source sequence rollback, gaps where continuity is required, unsupported currency, invalid instrument, and effective dates outside the approved snapshot window fail closed.

All monetary and quantity arithmetic uses Decimal / exact integer or rational arithmetic. Booleans, floats as authoritative amounts, NaN/Infinity, negative or ambiguous quantities, and non-canonical identifiers are rejected.

## 3. Approval and authority model

Manual cash movement requests require two distinct authenticated human approvers, with non-empty stable identity-provider subject IDs, distinct from the initiator and from each other. The approval binds the exact immutable request digest, amount, currency, account, direction, evidence digest, expiry and nonce. Changing any field invalidates prior approvals.

Provider-originated corporate-action facts require an allowlisted source and an independent signature/evidence verifier. A human review is required for ambiguous mappings, unsupported action types, conflicting source records, cash-in-lieu calculations, and any action that changes instrument identity. Two-person approval is required for manual overrides and corrections; a source signature alone does not authorize a local manual adjustment.

This project currently has structural approver-ID checks, not a production identity provider. Therefore no code may claim real two-person identity authentication until an external identity provider and key governance are integrated.

## 4. Atomic write boundary

A governed event writer must use the same canonical persistent SQLite file as the account, lots and unified-fill ledgers, begin one `BEGIN IMMEDIATE` transaction, and atomically:
1. verify account state, event source identity, source sequence and approval/evidence digests;
2. insert the immutable event envelope and source-evidence reference;
3. apply the cash delta and, where applicable, deterministic position/FIFO-lot transformations;
4. persist before/after cash and position snapshots or deterministic transition fields;
5. append the corresponding immutable accounting event;
6. persist an idempotency receipt and event-chain digest;
7. commit, or roll back every write on any failure.

No public API may write only the cash balance or only the position lots. No direct SQL balance seeding is an accepted workflow. The event writer must reject accounts under reconciliation/risk lock and must not clear any lock.

## 5. Accounting semantics

### Cash movement
- Deposit: positive cash delta, no position change.
- Withdrawal: negative cash delta; reject if it would make available cash negative or violate separately reserved/committed cash constraints.
- Fees and bank charges are separate explicit event components, never hidden inside a net amount.
- Cash movement does not fabricate a trade fill, risk-budget fill, or broker execution report.

### Cash dividend
- Bind entitlement to the verified instrument, record date, ex-date and payable date.
- Calculate entitlement from eligible quantity under the approved event rule; persist gross amount, withholding/tax components and net cash as separate values.
- Reversals/corrections reference the original event and use compensating immutable events; never update the original row.

### Split / reverse split / bonus shares
- Apply an exact ratio to every eligible open lot and the aggregate position in one transaction.
- Preserve total economic cost basis under the selected policy; recompute per-share cost exactly and retain residual precision.
- Fractional residuals are blocked unless a verified broker/issuer cash-in-lieu rule and rounding policy are present.
- Action effective time and position eligibility must be based on verified record-date/ex-date semantics, not current holdings alone.

### Rights / merger / delisting
- Treat rights entitlement, subscription, sale/expiry, instrument conversion and cash settlement as distinct typed events.
- Require verified conversion ratios, consideration, cash component, effective dates and resulting instrument master records.
- Unsupported or conflicting terms are quarantined as evidence and do not mutate cash or positions.

## 6. Audit and replay requirements

The account audit must reconstruct:
- cash = immutable opening cash + ordered cash movements + fill cash effects + dividend/settlement effects;
- positions and FIFO lots = opening position events + fills + corporate-action quantity transformations;
- realized/unrealized PnL and cost basis under explicitly versioned accounting policy;
- every event's before/after state and exact source/approval identity.

The replay order must be deterministic and policy-defined for events sharing an effective timestamp. Event IDs alone must not be used as a substitute for exchange/broker effective ordering. The audit must detect missing, duplicate, reordered, malformed, conflicting, or tampered events and lock the account on mismatch. A correction is a new compensating event, not an UPDATE/DELETE.

Property-based and adversarial tests must cover duplicate delivery, conflicting source IDs, sequence rollback, approval replay/expiry, initiator/approver collision, transaction rollback at every write boundary, negative withdrawal, partial corporate-action evidence, record-date eligibility, split precision, fractional residuals, corrections, concurrent posting, and full cash/position replay.

## 7. Migration and acceptance gates

1. Ship schema and deterministic pure calculation functions without enabling writes.
2. Add immutable event storage and idempotency constraints.
3. Add a writer behind a disabled feature gate; test atomic rollback and audit replay.
4. Add dual-approval and source-verification adapters with injected interfaces; production identity/signature implementations remain external.
5. Add migration validation for existing PAPER accounts; no inferred opening positions or cash movements.
6. Run the full backend, compile, dependency, archive and wheel checks on one exact source head.
7. Keep the feature disabled until independent review signs off on accounting policy, evidence sources and deployment controls.

## 8. Current implementation boundary

The current ledger supports `ACCOUNT_OPENED` and `UNIFIED_FILL_POSTED` accounting events. The above schema, APIs, approval model and replay semantics are a proposal; none of them should be represented as implemented. Existing fill-based audit logic must not be weakened to accommodate unmodeled cash or position changes. The recovery importer remains disabled, quarantined fills remain quarantined, and live trading remains disabled.


## 8. Implemented contract layer — no posting authority

The repository now includes `qiyun.accounting_event_contract` as a pure validation layer:

- An immutable event envelope binds local event/account identity, event type, source namespace and source event ID, currency, effective/creation timestamps, raw source payload digest, optional signer key/signature, source sequence, cash/quantity deltas and canonical terms.
- The source idempotency identity is derived from `source_namespace + source_event_id`. A repeated source identity with changed event content produces a different canonical digest and must be treated as a conflict by any future writer.
- Event terms are recursively frozen. The contract rejects binary floats, non-finite or out-of-range Decimal values, unbounded integer quantities, noncanonical identifiers and oversized evidence.
- Source evidence can be checked only through an injected verifier and explicit trusted-key allowlist; acceptance requires the verifier to return literal `True`.
- Dual approval validation requires exactly two distinct approvers, neither equal to the initiator, both bound to the same request digest, within their approval validity windows, with distinct nonces and independently verified signatures.

This is **not** the event writer described in sections 4–6. The module does not persist event rows, enforce source-sequence continuity, persist consumed approval nonces, authenticate human identities, manage trusted keys, mutate cash/positions/lots, or replay the account ledger. The verifier and allowlist are injected trust boundaries. No posting authority is created by constructing an envelope or validating two approval objects. A future writer must revalidate these contracts inside the same atomic transaction as all accounting changes and must use a durable nonce/idempotency store.


## 9. Event semantic validation scope

The current pure contract deliberately accepts only cash deposits, cash withdrawals, cash dividends, splits, reverse splits and bonus-share events:

- Deposit/withdrawal envelopes must carry decimal-string principal and fee terms. Their cash delta must exactly equal principal less fee for a deposit, or the negative sum of principal and fee for a withdrawal. Cash movement events cannot also carry an instrument or share-quantity change.
- Dividend envelopes bind instrument, eligible quantity, gross per-share amount, gross amount, withholding amount and net amount. The gross amount must equal eligible quantity times gross per share; net must equal gross less withholding; and cash delta must equal net. A zero net amount is allowed. No tax rate or jurisdiction policy is inferred.
- Split/reverse-split/bonus envelopes require an instrument and positive integer numerator/denominator, and cannot include a cash delta or a precomputed share-quantity delta.
- Rights, merger/conversion, delisting settlement and manual correction event types remain rejected until their independent source, entitlement, conversion and cash semantics are specified.

These checks validate internal arithmetic and event shape only. They do not prove entitlement, calculate available cash after reservations, settle tax, perform corporate-action lot allocation, or authorize posting. The future writer must perform all entitlement/source checks and exact account-state validation inside the same transaction as the event insert and cash/position updates.


## 10. Implemented atomic PAPER cash-event writer

The event contract is now consumed by `UnifiedFillCoordinator.post_accounting_event` for only three event classes: `CASH_DEPOSIT`, `CASH_WITHDRAWAL` and `CASH_DIVIDEND`.

The method requires a trusted source-key allowlist and an injected source verifier returning literal `True`; it requires two distinct non-initiator approvals bound to the exact canonical event digest, each with a distinct nonce and a maximum 15-minute validity period. The transaction uses `BEGIN IMMEDIATE`, checks source idempotency/conflicts and optional monotonic source sequence, checks account locks and current cash, verifies dividend quantity against current PAPER lots, then atomically writes the accounting event, updates cash, persists an idempotency receipt, persists raw source bytes/signature, and consumes both approval nonces with their signed approval evidence. Exact duplicate source events return the original receipt; conflicting content and nonce replay are rejected.

The internal account audit replays fill and cash events in event-ID order, checks the final cash aggregate, and cross-checks event receipts, source evidence digest and approval nonce evidence. SQLite triggers protect the new receipt, source-evidence and nonce journals against ordinary UPDATE/DELETE.

**Explicit limits:** share corporate actions remain disabled at the writer because split/reverse-split/bonus handling must transform FIFO lots and be replayed against immutable fills. The writer does not establish record-date entitlement, tax policy, cash-reservation policy or independent provider truth. Injected verifiers are not a production identity provider or key-management service. This remains a single-host PAPER SQLite reference implementation, not production/HA or broker reconciliation.

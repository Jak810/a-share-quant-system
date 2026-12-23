# V1.55.3 UNKNOWN Order — Out-of-Band Incident Runbook

Status: **operator procedure / manual reconciliation only**  
Applies to: V1.55.3 PAPER/reference environment. This runbook is not a broker integration, an automated recovery feature, or permission to trade live capital.

## 1. Trigger conditions

Use this runbook when any of the following occurs:

- an order enters `UNKNOWN` after an ambiguous submission/cancel outcome;
- broker cumulative filled quantity differs from the locally posted fill quantity;
- the account has an active `reconciliation_locks` entry;
- execution identity, sequence, nonce, signature, or event ordering is contradictory or incomplete.

Treat the account as operationally restricted until a separately authorized human reconciliation process is complete. Do not infer that a timeout means rejection or cancellation.

## 2. Immediate containment

1. Stop initiating new risk for the affected account through the approved operator control plane. If no independently verified control plane exists, stop the PAPER exercise and escalate; do not improvise a database edit.
2. Do not retry the original order submission. Do not submit a replacement order, amend, or cancel based solely on a local timeout or an unverified status.
3. Preserve the UNKNOWN state and the full remaining reservation. Preserve any account reconciliation lock.
4. Do not call legacy acknowledgement, cancel-confirmation, rejection, or UNKNOWN-resolution APIs with caller-generated identifiers.
5. Do not set `reconciliation_locks.locked=0`, edit order status/filled quantity, delete evidence, or alter budget/cash/position tables manually.
6. Record the incident timestamp in UTC, account reference, local order ID, incident trigger, operator identity, and the exact software commit/version. Keep credentials and secrets out of incident notes.

## 3. Evidence collection — read-only

Collect source-native records without modifying the local ledger:

- original order intent and locally persisted client order ID;
- broker order acknowledgement or order query response, including broker order ID;
- broker order-status history and execution/fill history, not merely the latest status snapshot;
- each execution's broker-native execution ID, quantity, price, fees, event time, stream identity, sequence/watermark, and original payload;
- source identity/key version and independently verifiable signature or attestation, where the broker protocol supports it;
- local order, reservation, lifecycle-fill, execution-evidence, accounting, budget and audit snapshots;
- any duplicate, stale, missing, conflicting or out-of-order event observations.

Preserve original bytes where available. Compute and record SHA-256 digests of collected artifacts; a digest proves byte identity, not broker authenticity. Record collection time, collector identity, source endpoint/channel, and any transformations. Never replace original evidence with a spreadsheet transcription.

## 4. Independent reconciliation

A qualified reviewer who is not the original operator should compare broker-native records with the local ledger.

Required checks:

- bind account, local order, client order, broker order, instrument, side and original quantity;
- reconstruct the broker execution history and independently sum executed quantities;
- reconcile broker cumulative filled quantity against local posted fills, with each execution mapped exactly once;
- verify execution identities are unique and investigate duplicate IDs or conflicting payloads;
- validate sequence numbers only within the broker-documented stream namespace; do not compare unrelated status and execution counters;
- reconcile gross consideration, fees, cash, positions/lots, reservation remaining/committed amounts, and all applicable risk-budget tiers;
- identify any missing evidence, unexplained difference, stale stream/reset, or unverifiable source identity.

A broker snapshot showing a cumulative quantity is not sufficient evidence to manufacture an individual fill. Missing executions must be obtained as source-native execution reports.

## 5. Resolution authority and records

The out-of-band reviewer may recommend a disposition, but must not represent that the V1.55.3 application has automatically repaired its books.

Record:

- evidence inventory and SHA-256 manifest;
- broker protocol/source identity and verification method;
- order identity binding and execution-by-execution reconciliation;
- all quantity, cash, fee, position and budget calculations;
- unresolved differences and explicit disposition;
- operator and independent reviewer identities, timestamps, and approvals;
- the exact system state before and after any separately authorized remediation.

If the local application has no supported, tested, independently authorized reconciliation-only importer, **do not manually force the local books to match**. Keep the account restricted, preserve the evidence, and escalate to the system owner for a separately reviewed code change and regression suite. Any correction outside the application must be performed only under the organization's approved accounting/control procedure, with the application kept out of service for that account until a controlled, independently checked re-baseline is approved.

## 6. Reopening gate

Do not reopen the account merely because one order appears resolved. Reopening requires all of the following:

- complete independent broker-to-ledger reconciliation for the entire account;
- no unexplained order, execution, cash, position/lot, fee, reservation, or budget differences;
- verified evidence provenance and replay/sequence integrity;
- independent review and dual-control authorization under the organization's identity policy;
- a tested, auditable mechanism to apply any required corrections without bypassing normal controls;
- post-correction full-account audit with retained evidence.

The current V1.55.3 reference implementation does not provide the production identity, reconciliation-only posting path, multi-host serialization, or dual-control service needed to satisfy this gate automatically. Until those components are implemented and independently accepted, keep this release PAPER/research-only.

## 7. Prohibited shortcuts

- No caller-controlled `allow_locked`, `force`, or equivalent bypass flag.
- No status-only transition from UNKNOWN.
- No direct overwrite of cumulative filled quantity.
- No synthetic fill constructed from a cumulative snapshot.
- No reservation release based on an unverified cancel/reject claim.
- No clearing of a reconciliation lock before independent full-account reconciliation.
- No claim of exactly-once broker delivery or production recovery from SQLite single-host tests.

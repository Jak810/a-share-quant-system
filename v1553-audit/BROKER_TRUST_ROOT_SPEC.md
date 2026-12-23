# Broker Trust Root and Execution Evidence Integration Specification

Status: design specification; **not implemented as a production service**.
Scope: G-001, G-002, G-013 and G-024 trust boundary for A-share broker evidence.
Applies to: production adapter design, sandbox acceptance, and release review.

## 1. Security objectives

The system must establish that each imported order, fill, position and cash report:

1. was produced by the broker/source registered for the exact account and environment;
2. was signed by a currently trusted key belonging to that source;
3. has not expired, been revoked, replayed, reordered, or altered;
4. is bound to the expected report type, account, source, schema, sequence and observation time;
5. remains verifiable at the time of final reconciliation approval, not merely at ingestion.

A caller-supplied Python object, database row, HMAC test fixture, local snapshot, or successful CI run is not an independent trust root.

## 2. Trust domains and separation

- **Broker/source domain:** owns report signing keys and execution/report generation. Private keys never enter this repository or application runtime.
- **Trust administration domain:** approves source-to-account/environment bindings, key enrollment, rotation, suspension and revocation. It is separately authenticated and audited.
- **Application domain:** receives signed reports and public verification material; it cannot enroll its own trusted broker keys or override revocation.
- **Human approval domain:** authenticates two distinct authorized approvers independently of the application database. Application user IDs alone are not proof of identity.
- **Research/CI/PAPER domains:** use fixture identities only and have no production trust-admin permissions or production credentials.

Production trust administration and broker evidence verification must be hosted and operated in the approved China production security boundary, subject to broker, legal, and regulatory requirements. Development and CI must use separate keys, endpoints, accounts and trust registries.

## 3. Canonical signed report envelope

Every report must be a versioned envelope containing at minimum:

- schema_version and canonicalization_profile;
- environment (sandbox or production);
- broker_source_id and key_id;
- account_id and report_type (ORDERS, FILLS, POSITIONS or CASH);
- source_sequence and report_id;
- as_of timestamp, issued_at timestamp and expiry;
- nonce or unique report identifier suitable for replay detection;
- payload_sha256 and the exact payload;
- signature_algorithm and signature bytes.

The signature must cover every security-relevant envelope field and the canonical payload. The implementation must define one canonical byte representation and reject duplicate JSON keys, non-finite numbers, ambiguous encodings, unknown critical fields and unsupported schema versions. Canonicalization and signature profiles must be versioned and fixed by the integration contract; no implicit algorithm negotiation is allowed.

The report parser must preserve the exact received raw bytes for archival and compute a digest before parsing. A parsed/re-serialized object is not a substitute for the original signed bytes.

## 4. Trust registry data model

The independently administered registry must bind:

- source_id -> broker/legal entity and source service identity;
- source_id + account_id + environment -> permitted report types and account scope;
- key_id -> source_id, public key/certificate, algorithm profile, not_before, not_after, status and registry version;
- source/account binding -> status, effective dates and permitted schema/profile versions.

Key and binding states are explicit: PENDING, ACTIVE, SUSPENDED, REVOKED, EXPIRED and RETIRED. Only ACTIVE records within their validity interval may verify new reports. Unknown, missing, ambiguous, stale or unavailable registry state fails closed.

The application must not infer account authorization from a valid signature alone. A valid key for one account or environment must never authorize another.

## 5. Rotation, suspension and revocation

1. Enroll a new public key only after out-of-band broker identity and ownership verification, dual administrative approval, and an immutable audit event.
2. Support a bounded overlap window where old and new keys are both active, with explicit start/end times and sequence cutover rules. Never silently accept indefinite overlap.
3. Record the registry version and key ID used for every verification.
4. Revocation and suspension take effect according to a defined authoritative timestamp and monotonic registry version. Emergency revocation must invalidate cached trust promptly.
5. A verifier must not accept a cached ACTIVE state beyond its short, explicitly configured freshness bound. If the registry cannot be refreshed within that bound, verification fails closed.
6. A report signed before revocation is not automatically acceptable after revocation; acceptance policy must be explicit and report-specific, with immutable audit evidence.
7. Key compromise requires immediate revocation, account freeze, evidence quarantine, affected-report discovery, and controlled re-reconciliation. Rotation is not a substitute for incident response.

## 6. Atomic verification contract

The production verifier must perform one logically atomic verification decision against a single current trust snapshot:

- resolve the source/account/environment/report-type binding;
- resolve key_id and current key state;
- check validity interval, revocation, registry version and profile;
- verify the signature over the exact canonical envelope;
- validate report time, expiry, schema and source sequence policy;
- return the registry version, key ID and verification decision for audit.

The existing application protocol separates an early is_source_authorized lookup from verify(report). The early lookup is scoped to account/source/environment/report type; it is not a cryptographic authorization and must not be cached as proof. The second operation MUST independently re-read and enforce the current key-specific trust snapshot. It must not trust or reuse the earlier boolean result. The implementation must document its consistency guarantee and maximum revocation propagation delay. If it cannot guarantee a current enough trust snapshot, it returns failure.

The verifier returns literal boolean True only for a complete success. Exceptions, timeouts, unknown states, stale registry versions, partial validation, or truthy non-booleans are rejection conditions.

## 7. Replay, ordering and recovery

Replay controls are scoped at least by environment, source, account and report stream. Persist unique report IDs/nonces and source sequence numbers under an atomic transaction. Duplicate IDs, reused nonces, sequence rollback, conflicting duplicate payloads, and unexplained gaps must be quarantined and trigger the configured account freeze/reconciliation process.

Sequence gaps may be legitimate only where the broker protocol explicitly defines recoverable pagination or stream resumption. Recovery must fetch and verify the missing range; it must not reset the sequence counter or accept a caller assertion.

Persist raw evidence, canonical digest, key ID, registry version, verification time, parser/profile version and quarantine disposition in an independently protected evidence archive. A local SQLite immutable trigger is defense in depth, not WORM storage.

## 8. Failure and operational policy

- Registry unavailable or stale: reject new evidence and keep the account locked.
- Unknown key/source/account mapping: reject and quarantine.
- Expired/revoked/suspended key: reject and quarantine.
- Signature or canonicalization mismatch: reject and quarantine.
- Duplicate/reordered/conflicting report: quarantine and freeze according to the affected account scope.
- Clock uncertainty beyond configured tolerance: reject; do not silently widen the window.
- Evidence archive unavailable: do not process the report or release reservations.
- Trust administration change during final unlock: re-read current trust within final approval; if consistency cannot be established, reject unlock.

All trust administration events, verifier decisions, registry versions, key IDs, failed checks and operator actions must be exported to an independently controlled, append-only audit destination. Audit retention and access controls are governed separately from the trading database.

## 9. Required acceptance tests before production

- Valid report for correct source/account/environment/type succeeds.
- Valid signature for a different account, environment or report type fails.
- Unknown, suspended, expired and revoked keys fail.
- Revocation between preliminary source lookup and cryptographic verification fails.
- Registry outage and stale-cache expiry fail closed.
- Rotation overlap accepts only the explicitly allowed keys and time window.
- Old key fails after cutover/revocation.
- Signature tampering, payload tampering, duplicate JSON keys and unsupported algorithms fail.
- Duplicate report ID, nonce, broker execution ID and source sequence are detected atomically.
- Sequence rollback, gaps, reordered reports and reconnect replay follow documented recovery behavior.
- Trust change between reconciliation PASS and second-person unlock blocks unlock.
- Trust change between two approvals blocks final unlock.
- Process crash at every persistence boundary leaves evidence, locks and reservations in a recoverable fail-closed state.
- Independent security review and broker sandbox evidence confirm the implementation, not just unit tests.

## 10. Release gates and implementation ownership

The repository supplies an application-side signed-envelope verifier and `BrokerExecutionReportVerifier` adapter in `backend/qiyun/broker_trust.py`. The adapter requires a source-scope lookup, then independently fetches a fresh key-specific snapshot, verifies the signature, and binds the `FILLS` envelope and complete payload to the exact `ExecutionReport`. The raw signed envelope is persisted in `UnifiedFillCoordinator`'s immutable execution evidence within the same PAPER fill transaction, with a digest checked by the local audit. The raw-envelope field remains optional only for backward-compatible PAPER fixtures; the production adapter rejects missing bytes. This is application wiring, not a production trust service. The repository does **not** supply the production registry/scope service, broker signing keys, approved asymmetric verification backend, certificate lifecycle, KMS/HSM integration, independent approver identity service, WORM archive, vendor-specific transport or sandbox evidence.

Production implementation must be delivered as separately reviewed components with named operational owners, threat model, deployment architecture, recovery procedures, key-compromise runbook and broker-sandbox evidence. No production order permission may be granted until G-001/G-002/G-013/G-024 pass independent review and all applicable release gates are approved.


## 11. Application integration status — 2026-12-23

The existing `ExecutionReportVerifier` injection point is now supported by `BrokerExecutionReportVerifier`; no alternate fill-booking path was introduced. `UnifiedFillCoordinator` invokes the adapter before posting any order, budget or accounting mutation, and stores the exact signed envelope bytes plus SHA-256 digest in the same transaction as the fill evidence. Duplicate report IDs/nonces/source sequences remain covered by the existing unique constraints and monotonic sequence check. The raw bytes are retained for audit; the local SQLite database is not a WORM archive and does not provide multi-host transaction guarantees.

The trust registry contract now requires both an early account/source/environment/report-type scope lookup and a separate key-specific snapshot lookup. Production implementations must make the latter linearizable/current within the documented freshness bound. The adapter is not production-usable until those services, broker-issued public keys, the approved asymmetric backend, KMS/HSM operations and broker sandbox acceptance are supplied and independently reviewed.


## 12. Per-report verification receipt and persistence

For each accepted FILLS envelope, the verifier returns an immutable per-invocation receipt containing key_id, registry_version, verified_at and envelope_sha256. The adapter must produce the receipt from the same trust snapshot and signature-verification operation used to accept the report; implementations must not communicate receipt data through shared mutable instance state. The fill coordinator persists the receipt fields and original signed bytes atomically with the PAPER fill evidence. Its local audit cross-checks the receipt against the immutable fill result and recomputes the envelope digest. Legacy PAPER rows without signed envelopes retain NULL receipt fields and cannot be promoted to production-authenticated evidence.

A receipt is an application audit record, not an independent attestation of the registry or verifier. Production receipt integrity still depends on the separately operated trust service, trusted clock, approved signature backend, independently controlled WORM archive and external audit controls. Receipt metadata alone never opens a production trading gate.


## 13. ORDERS terminal-report adapter

The application adapter for terminal order reports must verify a broker-signed envelope with report_type=ORDERS, not reuse a FILLS-only verifier. It must bind the exact account, source, environment, report ID, source sequence, nonce, as_of and canonical report payload. Source-scope authorization and key-specific signature verification are separate checks. The lifecycle coordinator rechecks trust after obtaining its local write lock and persists the raw envelope and per-report receipt in the same transaction as terminal status and hierarchical reservation release.

The local second check reduces the revocation race but is not a distributed transaction with the external registry. A production registry must define linearizable reads, revocation fencing/leases and failure semantics so a key cannot be revoked between final authorization and accepted commit without an auditable outcome. Historical PAPER terminal reports without raw signed envelopes remain unverified.


Terminal report receipt fields must also be copied into the append-only lifecycle confirmation event. The account-level internal audit cross-checks the report row against that event, recomputes the raw-envelope digest and validates key ID, registry version and verification timestamp. This local cross-check detects one-sided metadata substitution; it is not a WORM guarantee against an attacker able to rewrite the entire database and all audit records.


## 14. Signed-envelope validity interval

The application verifier enforces a maximum signed-envelope lifetime of 600 seconds by default, in addition to checking that issued_at/expires_at are timezone-aware, ordered, unexpired and within clock-skew policy. Production broker profiles may choose a stricter bound after sandbox validation; widening the maximum requires an explicit reviewed policy change. This limits long-lived replay windows but does not replace nonce/source-sequence replay controls or key revocation.

## 13. Signed ORDERS terminal reports and local evidence audit

Terminal order-status reports use a distinct ORDERS scope and verifier; they must not be treated as FILLS reports. The canonical payload binds account, order, source sequence, status, cumulative filled quantity, order attributes, as-of time and nonce. The signed envelope additionally binds the report ID and trust-registry snapshot. A per-report receipt is persisted with the original envelope in the same transaction as the terminal report and reservation release.

The lifecycle coordinator rechecks the trust snapshot after obtaining its write lock. It refuses to release reservations if the key was revoked while waiting for the lock. Its local evidence audit cross-checks the row against the append-only confirmation event, recomputes the envelope digest and validates receipt metadata. Audit mismatch locks the account. Historical PAPER reports without signed envelopes remain explicitly legacy evidence.

The local audit detects persistence divergence; it does not independently establish broker truth, registry authenticity, trusted time or cryptographic key custody. Production requires an external trust service, KMS/HSM, trusted time and independently controlled WORM audit retention. The SQLite coordinator is not a distributed production execution service.


## 14. Late execution report after authoritative cancellation

An authenticated FILLS report received after an ORDERS cancellation has committed is a terminal-state contradiction and must enter quarantine; it must not be silently discarded or treated as an ordinary bookable fill. The local containment transaction must atomically:

- Preserve the complete verified report evidence and its digest in the quarantine record.
- Lock the affected account against new risk.
- Re-hold the reservation's full uncommitted risk remainder across ACCOUNT, ASSET and STRATEGY scopes, without double-counting already committed risk.
- Mark the reservation UNKNOWN so released budget capacity cannot be reused.
- Append an immutable reconciliation event linking the report identity, order, reservation, re-held amount and reason.

The order's terminal state is not rewritten to pretend the cancel never happened. Nor does quarantine claim that the report is the final broker position. Recovery requires independent broker ORDERS, FILLS, positions and cash reconciliation, a consistent cumulative-fill calculation, an auditable resolution record and a separately authorized account unlock. No ordinary fill ingestion or new order is allowed while the reconciliation lock remains set.

For a cancel-vs-fill race, the SQLite write lock defines the local serialization point. If the fill transaction wins, the terminal cancel report must fail its state/cumulative-quantity checks. If the terminal cancel transaction wins, the subsequent authenticated fill must be quarantined and the uncommitted risk re-held. Both outcomes remain locked when a contradiction or terminal reconciliation condition exists; the test suite must assert each outcome's own budget invariant rather than assuming every race releases the reservation.

This local SQLite mechanism is single-host containment only. It does not replace an external linearizable trust service, independent broker reconciliation, WORM evidence retention, or operational two-person unlock controls.


### Repeated late-report idempotency

Quarantined FILLS reports participate in the source-sequence monotonicity fence. A later distinct report may be retained as additional quarantine evidence only when its source sequence is strictly newer. Repeated containment must not multiply the same order's risk reserve: compare the target uncommitted reservation remainder with the reservation's already-held remainder and add only the positive shortfall to ACCOUNT, ASSET and STRATEGY budgets. The quarantine record and append-only event must preserve each report identity, while the reserve re-hold remains idempotent per order. A duplicate or non-monotonic report is quarantined/fenced without creating another reserve charge. Regression tests must cover two unique late reports, duplicate source sequence, and replay of the same report identity.


### Recovery implementation gate

The current `ReconciliationOnlyImporter` is an intentionally disabled contract scaffold. It rejects all write attempts and is not an operational late-fill recovery path. A broker-reported late fill that remains quarantined must cause the full-account reconciliation result to remain MISMATCH until an independently reviewed coordinator can safely apply the evidence to orders, fills, cash, positions, lots, fees and every hierarchical budget tier in one fenced transaction. The separate two-person unlock is permitted only after the reconciliation engine records a fresh PASS bound to the unchanged local-ledger fingerprint and revalidates all four report sources and current trust at final approval. Do not unlock around an unresolved quarantine or UNKNOWN reservation.


### Reconciliation PASS and unlock prohibition for unresolved evidence

A reconciliation run MUST return MISMATCH while the account has any unresolved execution-report quarantine row or any reservation in UNKNOWN state. This is an explicit hard gate in addition to ordinary ORDERS/FILLS/POSITIONS/CASH equality checks. A latest four-report snapshot that matches the currently booked ledger cannot override unresolved broker execution evidence, and no two-person unlock request may be based on such a state. Only a reviewed recovery coordinator may resolve the quarantine by verifying broker-native evidence, atomically applying the missing execution to every affected ledger and risk budget, and then obtaining a fresh independent full-account PASS. The existing disabled importer is not authorized to perform this operation.

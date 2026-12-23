# V1.55.3 Production-Readiness Review — Transaction Safety and Trust Boundaries

Review date: 2026-12-23  
Reviewed implementation/test head: `db4483135c7c6ff805577157a0704047eef90a6d` (documentation updated in later commits)  
Scope: G-001/G-002/G-003/G-013/G-023/G-024 code-path review. This is an engineering gap register, not a production certification.

## Executive result

The repository contains meaningful fail-closed paper-trading controls and atomic single-host SQLite transactions. It is **not production-ready for broker connectivity or live orders**. The main remaining blocker is not simply missing test coverage: the production trust root, broker adapter, durable distributed coordination, and independently authenticated reconciliation inputs do not exist in this package.

GitHub-hosted validation runs #500 and #501 passed the complete backend test suite, Python compilation, production wheel build, and wheel-content checks at the reviewed branch head. These results validate the tested package, not external identity, broker truth, high availability, or production deployment.

## Verified implementation facts

### G-001 — Cancel/terminal-state evidence

- `OrderLifecycleLedger.confirm_cancel()` and `reject_order()` are deliberately disabled. A caller-supplied identifier cannot release reserved risk.
- `reconcile_unknown_cancel()` is deliberately disabled. UNKNOWN is not cleared by a caller assertion.
- `apply_authoritative_terminal_report()` accepts only CANCELLED/REJECTED, checks timestamp freshness, calls an injected verifier, checks source sequence/nonce replay, checks cumulative filled quantity against the local ledger, and releases only remaining reservation within one SQLite `BEGIN IMMEDIATE` transaction.
- The ledger class does not construct or provide a production verifier. Tests use an accepting fixture verifier. The implementation docstring explicitly describes this as a single-host reference adapter.

**Remaining gate:** implement and independently review a broker/exchange adapter and production-grade source identity/signature verifier; bind account, environment, instrument, order, source sequence, nonce, terminal state and cumulative fills to the signed canonical message; exercise reconnect, delayed fills, duplicate/reordered reports and process-crash recovery against a broker sandbox. Until then, retain fail-closed behavior.

### G-002 — UNKNOWN recovery and reconciliation

- UNKNOWN transitions freeze the remaining reservation.
- The legacy UNKNOWN recovery method is closed.
- `ReconciliationEngine` verifies imported report signatures through an injected verifier, rejects stale/future reports and sequence rollback, checks ORDERS/FILLS/POSITIONS/CASH, pins an explicitly configured source for each report type, and locks on mismatches.
- A reconciliation PASS derives account cash and positions from the persistent PAPER accounting ledger. It records an account-scoped fingerprint across the local order, accounting, budget, fill, execution-evidence and risk-control books; the caller-supplied `paper_snapshot` is not trusted as local evidence.
- The final two-person unlock transaction recomputes the local-ledger fingerprint and re-verifies the latest four broker reports against current source trust before clearing the reconciliation lock. It also rechecks the independent risk-control lock.

**Remaining gate:** this remains a single-host PAPER-ledger integrity control. The local ledger is not independent broker truth. Production still requires independently authenticated broker account snapshots, production source registry and key lifecycle, externally governed human approver identities, and a multi-host consistency/fencing design. Stale, missing, mixed-source, replayed, changed-ledger and contradictory evidence must continue to fail closed.

### G-003 — Concurrency and failure recovery

- Order terminal reports and unified fills use SQLite `BEGIN IMMEDIATE` and have multi-process regression tests for selected duplicate/race cases.
- `UnifiedFillCoordinator` explicitly requires all component ledgers to share one SQLite database and documents itself as a single-host reference implementation.

**Remaining gate:** the current tests do not establish correctness across multiple hosts, independent database writers, network partitions, failover, or a production broker callback stream. A production design needs a single authoritative writer/consensus or equivalent fencing and idempotency protocol, crash-recovery tests at every commit boundary, and operational recovery drills. Do not treat SQLite's local transaction as a distributed transaction.

### G-013 — Production identity and key management

- No production identity/KMS/vault/key-rotation implementation is present in the reviewed `backend/qiyun/` package.
- Test verifiers and fixture secrets are test-only; an injected Python verifier object is an interface boundary, not itself a trust root.

**Remaining gate:** select a managed/HSM-backed key service appropriate to the China-hosted production environment; define source certificates, key ownership, least privilege, rotation, revocation, environment separation, audit logs, clock policy and incident response. Private keys must not be stored in source, ZIP archives, workflow logs, or ordinary application configuration.

### G-023 — Central risk authorization

- The legacy `CentralRiskService.verify_result()` always returns false because a caller-constructed result is not independent evidence.
- The legacy `assess_and_reserve()` path raises PermissionError and directs callers to the risk-controlled order coordinator.

**Remaining gate:** demonstrate that every production order path obtains a coordinator-issued immutable authorization bound to the exact account, policy version/hash, market snapshot, holdings/ETF look-through, budget reservation and order payload; prove no alternate API, process or credential can bypass the authorization boundary.

### G-024 — Execution-report authenticity and accounting

- `verify_execution_report()` binds the report fields to account/order/instrument/side/quantity/price/fees/time and checks cumulative quantity and content hash.
- `BrokerExecutionReportVerifier` now adapts raw signed `FILLS` envelopes to the existing `ExecutionReportVerifier` injection point. It requires a preliminary source/account/environment/type lookup, then independently fetches a fresh key-specific trust snapshot and verifies the asymmetric signature.
- The adapter binds envelope environment, report type, account, source, report ID, sequence, nonce, signature and the complete canonical fill payload to the exact in-memory `ExecutionReport`; missing raw envelope or any substitution fails closed.
- `UnifiedFillCoordinator` persists the exact received signed-envelope bytes and SHA-256 digest in immutable execution evidence alongside the existing fill/accounting transaction. Additive schema migration preserves older PAPER rows with NULL envelope fields; the internal audit checks any stored raw-envelope digest.
- The coordinator already invokes the injected verifier before ledger writes and stores the signed evidence in the same transaction as order, budget and accounting postings. The production adapter can now be supplied through that injection point; the package still does not instantiate a real broker client.

**Remaining gate:** no production trust registry or scope-lookup service, broker-issued public keys, approved asymmetric crypto backend, certificate lifecycle, KMS/HSM, vendor-specific adapter, independent WORM archive or broker sandbox evidence is present. The included tests use synthetic registry/key/backend fixtures and do not establish cryptographic production trust. Production source-sequence/reconnect behavior, terminal-report cross-stream coordination, late fills after cancel/UNKNOWN, and broker-side accounting reconciliation still require sandbox and independent security review.

## Release gates — must remain closed

1. No live broker credentials or real-order submission until G-001/G-002/G-013/G-024 pass independent review and broker-sandbox testing.
2. No production order permission until G-023 is proven to gate every order path and all policy hard limits are enforced centrally.
3. No multi-node deployment claim until G-003 is solved with a documented consistency/fencing model and failure drills.
4. No reconciliation unlock based only on caller-supplied snapshots, fixture keys, or two signatures that are not rooted in independently managed identities.
5. Keep research, backtest, CI, paper, staging and production credentials and networks separated. Research/LLM workers must never possess production order credentials.

## Next engineering work

1. Specify the production trust-root and broker adapter contracts before implementing vendor-specific code.
2. Define a canonical account snapshot envelope covering ORDERS/FILLS/POSITIONS/CASH, source identity, sequence, as-of time, nonce and schema version.
3. Add contract tests for mixed-source reports, source rotation/revocation, duplicate and reordered sequences, delayed fills after terminal reports, and crash recovery.
4. Define a multi-process/multi-host authority and fencing design; do not extend the single-host SQLite pattern by assumption.
5. Keep all live-trading entry points fail-closed until the above gates are independently verified.

## Evidence reviewed

- `backend/qiyun/order_lifecycle.py`
- `backend/qiyun/reconciliation.py`
- `backend/qiyun/execution_evidence.py`
- `backend/qiyun/unified_fill.py`
- `backend/qiyun/central_risk_service.py`
- `backend/tests/test_authoritative_order_terminal_reports.py`
- `backend/tests/test_reconciliation.py`
- `backend/tests/test_unified_fill.py`

## Additional G-002 review — mandatory four-book source pinning

The reconciliation engine previously allowed `required_sources` to be omitted. Although signatures were verified, a valid signature from an unpinned source did not prove that the report came from the account's designated authoritative source. This could allow a correctly signed but incorrectly configured source to contribute to a reconciliation PASS.

The engine now refuses PASS when no explicit source policy is configured for all four report types: ORDERS, FILLS, POSITIONS and CASH. The test fixture pins all four report types to its fixture broker, and a regression test proves that a complete, correctly signed report set plus a matching local snapshot still yields MISMATCH and keeps the account locked when the source policy is absent.

This closes the permissive default at the software contract level. It does not authenticate the real broker identity, establish source ownership, or supply production certificates/keys. The configured source IDs must still be provisioned and independently governed by a production trust root.

## Additional G-010 review — research execution queue lease ownership

The research queue originally identified an active lease by `worker_id` alone. If a worker process paused beyond its lease and a restarted process reused the same worker identity, the stale invocation could pass the completion ownership check after the job had been reclaimed.

This has been corrected:

- Every claim/reclaim now creates a cryptographically random per-claim lease token.
- The token is persisted with the job and replaced on reclaim.
- Completion must match both worker identity and the exact lease token under `BEGIN IMMEDIATE`; a stale invocation is rejected even if its worker ID is reused.
- The token is cleared on successful/failed completion. Only its SHA-256 digest is included in the append-only completion event; the raw token is not logged.
- Existing SQLite databases migrate by adding the nullable `lease_token` column.

Regression test: `test_expired_lease_fences_stale_worker_even_when_worker_id_is_reused`.

Cloud validation: GitHub Actions run #23 passed **539 backend tests**, including this regression, plus compileall and production wheel checks.

This is a single-host SQLite fencing improvement. It does not provide multi-host consensus, remote worker isolation, or proof that an injected experiment runner is independently trustworthy. Those remain production gates.

### G-010 dataset license gate correction

The dataset eligibility allowlist previously admitted `CC-BY-SA-4.0` and `CC-BY-NC-4.0` even though the project's own license policy classifies these as requiring review or research-only restrictions. For a potentially commercial A-share research platform, neither should be automatically eligible for experiment execution. The allowlist now fails closed for both; only `CC-BY-4.0` and explicitly permissive/internal dataset licenses remain automatically eligible. A regression test covers both blocked licenses. This is a conservative engineering gate, not a substitute for counsel reviewing each dataset provider's actual terms.

## Additional G-011 review — news instrument alias input validation

The deterministic news classifier accepted `aliases` values typed as sequences but did not reject a bare string. Since strings are iterable, a caller could accidentally configure a security's alias as individual characters; short or empty aliases could then spuriously map unrelated news to that instrument. The classifier now requires a mapping whose values are non-empty sequences of non-empty strings and rejects string/bytes values. Regression tests cover bare strings, empty aliases and empty sequences. This prevents malformed alias configuration from silently generating false instrument links; it does not validate the correctness or freshness of the alias master data itself.

## Additional G-011 review — event metric integrity and source-trust ceiling

Event metric validation now rejects booleans, NaN and positive/negative infinity; every confidence/impact/novelty/uncertainty/relevance value must be a finite numeric value in [0, 1]. This prevents Python's bool-as-int behavior and non-finite values from entering the event ledger.

The registry also joins each cited article to its registered source trust tier and enforces a conservative maximum confidence ceiling for the strongest cited source tier: OFFICIAL 0.95, VERIFIED_MEDIA 0.80, AGGREGATOR 0.55, UNVERIFIED 0.20. A caller cannot record confidence above that ceiling. Regression tests cover boolean/non-finite metrics and a VERIFIED_MEDIA confidence overrun.

Important limitation: source trust tiers are registry metadata, not cryptographic source authentication or independent editorial verification. The ceilings are conservative governance caps, not statistically calibrated probabilities. Production use still requires authenticated source identities, independent confidence calibration, cross-source dependence handling, and point-in-time validation.

## Additional G-011 review — source confidence and event-score input integrity

- Event metric fields now reject bool values and all non-finite numbers before persistence.
- Event confidence is capped by the strongest registered source tier among its cited evidence: OFFICIAL 0.95, VERIFIED_MEDIA 0.80, AGGREGATOR 0.55, UNVERIFIED 0.20.
- Regression coverage rejects a VERIFIED_MEDIA event confidence above its ceiling.

These are conservative input/governance limits, not calibrated probability estimates. Source tiers remain registry metadata and are not cryptographic authentication.

## Additional G-010 review — walk-forward input type integrity

- Window lengths, step and embargo must be integers but not booleans.
- Timestamps must be timezone-aware datetime instances.
- Gross returns, turnover, cost scenarios and drawdown thresholds must be real finite numeric values; booleans are rejected explicitly.
- Malformed timestamp objects and non-numeric cost sequences fail with controlled ValueError instead of leaking incidental TypeError.

The existing walk-forward evaluator provides chronological train/validation/test partitions, configurable embargo and cost-stress scenarios. It does **not** yet implement a complete multiple-testing correction, nested model-selection protocol, purged event-label overlap handling, or independent statistical calibration. These remain open research validation gates.

## Additional G-017 review — research lifecycle timestamp ordering

The algorithm research registry now enforces chronological ordering across the persisted experiment → validation → human approval → release-candidate packaging stages. Validation cannot predate the latest experiment; approval cannot predate the validation record; release-candidate packaging cannot predate the approval record. Each check is performed inside the same SQLite write transaction as the corresponding state transition.

Regression tests verify each reversed-time transition is rejected and that the candidate remains in its prior state.

Limitations: timestamps are caller-supplied timezone-aware values normalized to UTC. This is an internal consistency check, not a trusted timestamp authority, signed identity, immutable external audit log, or proof that a human actually performed the action. Production approval still requires authenticated identities, role-bound authorization, independent evidence verification, artifact/policy hash binding, and external tamper-evident audit.


## Additional G-010/G-017 review — validation evidence binding

The research lifecycle now requires a configured independent evidence-verifier interface before a candidate can enter VALIDATED. The validation manifest is canonicalized and SHA-256 hashed, and must bind the candidate ID, current algorithm code digest, latest experiment ID, dataset digest, experiment configuration digest, and validation report digest. The registry checks these values against its immutable experiment and candidate records before invoking the verifier. The manifest and verifier result are persisted in a separate immutable evidence table. Human approval re-checks the persisted manifest digest and its binding to the current candidate and validation report; missing or inconsistent evidence fails closed.

Regression coverage includes missing verifier rejection and rejection of a manifest that points to a different experiment. The test suite's accepting verifier is a test fixture only.

**Important trust boundary:** the injected verifier interface is not itself a production trust root. A production deployment must configure a separately administered verifier that fetches the exact code/data/config/report artifacts from controlled immutable storage, recomputes their hashes, verifies signed provenance/attestation and signer authorization, and rejects revoked or untrusted identities. A caller-supplied verifier or a verifier that simply returns true defeats the intended trust boundary. No KMS/HSM, signed CI attestation, artifact-store integration, or production verifier is included here. Therefore this change hardens the registry's fail-closed contract but does not certify validation evidence as authentic or make the system production-ready.


## Additional G-017 review — suspension/retirement timestamp monotonicity

The research-candidate suspension and retirement transitions now reject caller-supplied timestamps earlier than the candidate's latest persisted lifecycle change. The check runs inside the same `BEGIN IMMEDIATE` transaction as the state update and event append, so a rejected backdated transition leaves both candidate state and event history unchanged. Regression tests cover backdated repeated suspension and retirement after suspension.

This is an internal chronology invariant only. Actor identifiers and timestamps remain caller-supplied labels; production IAM, trusted time, and independently tamper-evident audit remain external release gates.


## Additional G-001/G-003 review — terminal evidence freshness at transaction boundary

A terminal order report's timestamp was originally checked before signature verification and before waiting to acquire SQLite's `BEGIN IMMEDIATE` write lock. A slow verifier or a contended writer could therefore allow a report to expire while queued, yet the stale report could still reach the reservation-release transaction.

The terminal-report path now rechecks the report's age after acquiring the write lock and before reading reconciliation state or mutating any ledger. If the report has expired while signature verification or lock acquisition was in progress, the transaction is rolled back and the order/reservation remain unchanged.

Regression test: `test_report_expiring_during_signature_verification_is_rejected` advances a controlled clock during verifier execution and proves the stale report cannot change order state, release budget, or persist terminal evidence.

This closes the local transaction-boundary freshness gap in the single-host SQLite reference adapter. It does not provide a trusted external clock, broker adapter, production trust root, or multi-host coordination. CI verification for the current commit is pending.


## Additional G-001/G-003 review — mandatory reconciliation lock at order admission

A fail-closed gap existed when the controlled order-admission service was initialized before the unified-fill coordinator: the order path treated the reconciliation-lock table as optional. If that table had not yet been created, a previously established reconciliation freeze could not be observed by the new-order gate.

The controlled order coordinator now creates the reconciliation-lock table as part of its own serialized BEGIN IMMEDIATE schema initialization. It no longer depends on the unified-fill coordinator having been constructed first. The existing in-transaction admission check therefore always has a lock table to consult; an active reconciliation lock rejects new order creation before reservation or order writes.

Regression coverage constructs the normal controlled-order coordinator, confirms the lock table exists without relying on unified-fill initialization, sets an account reconciliation lock, and proves that new order admission is rejected without creating a reservation or order.

This is an account-level new-risk admission barrier in the local single-host SQLite reference implementation. It does not prevent an authorized late fill or terminal broker report from being ingested to resolve an existing order; nor does it supply production-grade multi-host fencing, broker trust roots, or an independently operated reconciliation service.


## Additional G-017/G-023 review — recheck account freezes when consuming PAPER authorization

A time-of-check/time-of-use gap existed between PAPER authorization issuance and consumption. The account could enter reconciliation or risk-control freeze after order admission had created an authorization but before a downstream execution component consumed that authorization. The consume path previously validated the token and order evidence but did not re-read the account freeze state.

PAPER authorization consumption now runs inside its existing write transaction and requires both reconciliation-lock and risk-control-lock tables to exist. It reads both account-level lock states before changing authorization status. A missing lock table or an active freeze rejects consumption; the authorization remains unconsumed. Regression tests independently establish each freeze after issuance and verify that consumption fails while the authorization remains ISSUED.

This closes the local PAPER authorization-consumption window only. A production execution gateway must still enforce the same account freeze atomically at its own final dispatch boundary; a local PAPER token is not a broker-side cancellation or execution guarantee.

## Additional G-001/G-003 review — independent account lock domains

The reconciliation service previously reported account lock state using only `reconciliation_locks`, while order admission also checks the separate `risk_control_locks` domain. Its two-person reconciliation unlock could therefore clear the reconciliation lock and report success even when an independent risk-control freeze remained active.

The reconciliation schema now ensures the shared `risk_control_locks` table exists. The public account lock-state query reports locked when either lock domain is active. A reconciliation unlock request is refused while the independent risk-control lock is active, and the final approval transaction rechecks that lock after collecting the second approval. A risk freeze introduced between approvals prevents the final approval from committing; it does not clear or modify the risk-control lock. The reconciliation unlock operation only clears its own lock domain.

Regression tests cover combined lock-state reporting, refusal to request reconciliation unlock while risk-frozen, and a risk freeze introduced after the first approval. The latter verifies that the second approval is rolled back and the account remains locked.

This is still a local single-host SQLite control. It does not establish an independently authenticated human role system, durable cash/position ledger truth, external audit, or production-grade distributed fencing. In particular, a caller-supplied paper snapshot is not a substitute for a durable, independently verified local cash/position ledger.

## 2026-12-23 — Persistent local-ledger binding for reconciliation unlock

The reconciliation engine now derives its own deterministic, account-scoped SHA-256
fingerprint from the persistent PAPER accounting, order lifecycle, central budget,
reservation, fill, unified-fill, execution-evidence, and risk-control books using
the same SQLite write transaction. The caller-supplied `paper_snapshot` argument
is retained for API compatibility only and is not accepted as local evidence.
A reconciliation PASS requires an initialized local accounting account and all
required local books; broker POSITIONS and CASH reports are compared against
positions derived from persisted accounting lots and persisted cash.

The local-ledger fingerprint is stored with each reconciliation run and unlock
request, included in the signed two-person approval message, rechecked when an
unlock request is created, and recomputed under `BEGIN IMMEDIATE` during final
approval. Any missing book or fingerprint drift prevents unlock. This is a
PAPER-ledger integrity control only: it does not make the local ledger an
independent broker authority, does not replace independently authenticated
broker cash/position evidence, and does not satisfy production identity/KMS/HSM
or multi-host transaction requirements. Production reconciliation remains
blocked until those external trust and deployment controls are independently
implemented and accepted.

## 2026-12-23 — Revalidate broker-source trust at final unlock

The two-person unlock path now re-verifies each latest persisted ORDERS,
FILLS, POSITIONS and CASH report against the currently injected evidence
verifier while holding the final `BEGIN IMMEDIATE` transaction. This is
in addition to checking the immutable report envelope hashes, freshness,
source pinning, report-time skew, and local-ledger fingerprint. If a source
key is revoked, a source trust-registry lookup no longer authorizes the
account/source pair, or verification raises/fails, the unlock request is
marked REJECTED and the account remains locked.

This closes the interval in which a report could be valid at import/PASS time
but no longer trusted at the final human approval. The included HMAC verifier
is a test fixture only; this change does not supply production broker key
management, revocation infrastructure, independent source governance, or a
production asymmetric-signature verifier.


## Additional G-013/G-024 review — execution-source revocation race

The execution-report verifier contract now explicitly requires two checks:

- An initial account/source authorization lookup rejects sources not registered for the account.
- The cryptographic verify(report) operation must independently re-read current source trust and key status, including expiry and revocation, while verifying the signed canonical report. It must not rely on the earlier lookup result.

This second check closes the application-level time-of-check/time-of-use gap where a broker source key is revoked after scope lookup but before signature verification. A regression test simulates that ordering and proves the report is rejected when verification observes the revocation.

**Boundary:** this is a verifier contract plus a fail-closed regression test, not a production key registry or KMS implementation. No production asymmetric key store, atomic trust-registry service, broker adapter, certificate lifecycle, or external revocation feed has been implemented. G-013/G-024 therefore remain open and live trading remains disabled.


## 2026-12-23 — Execution-source revocation race regression and CI

The execution report verifier contract requires an account/source authorization lookup and a separate cryptographic verification operation that re-reads current trust and key status, including expiry and revocation. A regression test revokes the source between those two operations and verifies that the execution report is rejected. This tests the fail-closed contract; it does not implement an atomic external registry, asymmetric cryptography, KMS/HSM storage, certificate issuance, or broker connectivity.

The resulting branch head `02050b24f11d7181d43497b0cf86c8a6ca77a2b1` passed GitHub Actions #500 and #501, including the complete backend test suite, Python compilation, production wheel build, and test-helper exclusion checks. CI success is not production certification.


## 2026-12-23 — Broker signed-envelope verifier foundation

Added `backend/qiyun/broker_trust.py` with a strict signed-envelope parser and fail-closed verification flow. It rejects duplicate JSON keys, unsupported envelope schemas, floating-point payload values, payload digest mismatches, invalid time windows, unknown scopes, inactive/expired keys, stale registry snapshots, and non-literal-True signature results. The verifier obtains exactly one trust snapshot for the complete source/account/environment/key tuple and passes the canonical signed bytes to an injected signature backend. The new regression suite covers scope mismatch, revocation/status, expiry, registry outage/staleness, schema ambiguity, payload tampering and signature backend failures.

**Integration boundary:** this is an application-side verification primitive, not a production trust service. The registry and asymmetric signature backend are injected interfaces; no production registry, broker-issued key material, KMS/HSM, certificate lifecycle, or broker-specific adapter is present. The current `ExecutionReport` object and `UnifiedFillCoordinator` path have not yet been migrated to carry and verify this complete raw signed envelope (including environment, key ID, issue/expiry, schema and report type). The new module is therefore not yet the live execution-report verifier. Production release gates remain closed.


## 2026-12-23 — Signed execution envelope integrated with PAPER fill evidence

The signed-envelope verifier now has a concrete adapter for the existing execution-report contract. The adapter requires the trust registry's explicit account/source/environment/report-type scope lookup, then obtains a separate fresh key-specific snapshot during cryptographic verification. It accepts only a `FILLS` envelope and requires every outer binding and the complete signed payload to equal the exact `ExecutionReport` presented for booking. The raw signed bytes are stored with the immutable execution evidence in the same SQLite transaction as the PAPER fill; the local audit recomputes their SHA-256 digest.

The `signed_envelope` field is optional on the shared dataclass only for backward-compatible PAPER fixtures. The production adapter rejects a missing envelope. Existing databases are migrated additively; historic fixture rows remain without raw-envelope evidence and must not be reclassified as production-authenticated reports.

**Boundary:** this closes the application wiring and raw-evidence persistence gap, not the external trust gap. Production still needs an independently operated source-scope/trust registry, current key snapshots, broker-issued public keys, a vetted asymmetric signature backend, KMS/HSM governance, broker-specific transport/adapter, WORM evidence retention, sandbox acceptance and independent security review. No live broker connectivity or live trading is enabled.


## 2026-12-23 — Execution evidence identity cross-audit

The PAPER ledger's internal audit now cross-checks the execution-evidence account, order, source ID, broker execution ID, source sequence and cumulative filled quantity against the immutable unified-fill result record. The cumulative quantity is now included in that result record. A regression test drops the SQLite update trigger, substitutes the stored source ID, and verifies that the audit reports MISMATCH and locks the account. This detects local metadata substitution independently of the raw-envelope byte digest; it does not replace broker signature verification or external immutable retention.


## 2026-12-23 — Persisted broker verification receipts

The signed execution-report adapter now exposes the exact immutable verification receipt produced by the same cryptographic verification operation: broker key ID, trust-registry version, verification timestamp and raw-envelope SHA-256. The UnifiedFillCoordinator persists these fields alongside the raw signed envelope and execution evidence in the same SQLite transaction as the PAPER fill. Existing databases receive additive nullable columns; legacy PAPER fixtures without signed envelopes remain explicitly unverified and retain NULL receipt fields.

The internal audit cross-checks the persisted receipt against the immutable unified-fill result record, validates its timestamp/version/key fields and recomputes the raw-envelope digest. A regression test demonstrates that replacing the stored registry version after bypassing SQLite triggers produces MISMATCH and locks the account. The verifier receipt is returned per invocation; no shared mutable last_verified state is used, avoiding cross-report concurrency races.

**Boundary:** receipt persistence records what the injected verifier claims it verified; it does not independently prove the registry's truth, signer identity or timestamp. Production still requires a separately operated linearizable trust service, authenticated trusted time, broker-issued keys, approved asymmetric cryptography, KMS/HSM governance, WORM retention, broker sandbox acceptance and independent security review. Live trading remains disabled.


## 2026-12-23 — Signed ORDERS terminal-report integration

A dedicated BrokerOrderTerminalReportVerifier now verifies broker-signed ORDERS envelopes for CANCELLED/REJECTED terminal reports. It requires account/source/environment/ORDERS scope authorization, a fresh key-specific trust snapshot, the exact report ID and source sequence, the envelope nonce and as-of timestamp, and byte-for-byte-equivalent canonical payload semantics. The order lifecycle coordinator persists the raw signed envelope, digest, key ID, trust-registry version and verification timestamp with the terminal report.

The lifecycle coordinator performs a preliminary verification and then re-reads source authorization and verifies the signed report again after acquiring its SQLite write lock, before releasing any remaining reservation. Existing PAPER verifiers remain supported as test/legacy adapters; a signed envelope without a complete verifier receipt is rejected. Existing lifecycle databases receive additive nullable columns; historical reports remain unverified.

**Boundary:** the second verification narrows the local revocation window but cannot make an external trust registry and SQLite commit one distributed atomic transaction. Production still requires a linearizable/lease-backed trust service, explicit revocation semantics, trusted time, approved asymmetric signature backend, KMS/HSM, external immutable evidence retention, broker-specific integration and independent review. No production broker access or live order authority is enabled.


## Additional G-001/G-013 review — terminal receipt cross-audit

The internal account audit now cross-checks each persisted signed terminal ORDERS report against its append-only lifecycle confirmation event. It recomputes the raw-envelope digest and compares key ID, trust-registry version and verification timestamp across the report row and the immutable event payload. A regression test alters the stored trust version after bypassing the SQLite update trigger and confirms that the account audit returns MISMATCH and locks the account. Historical unsigned PAPER terminal reports remain valid only as explicitly unverified legacy evidence with NULL receipt metadata.


## Additional G-013/G-024 review — signed-envelope lifetime bound

The broker envelope verifier now rejects signed validity intervals longer than 600 seconds by default. Both FILLS and ORDERS adapter constructors expose this as a validated policy parameter so a production profile may select a stricter bound after broker sandbox testing. Regression coverage rejects oversized validity windows and invalid boolean configuration values. This is a replay-window reduction only; nonce/sequence checks, key revocation and external trust governance remain required.

## 2026-12-23 — Signed ORDERS terminal-report evidence

The terminal order lifecycle now has a separate broker-signed ORDERS verifier, distinct from FILLS verification. It binds the canonical report payload to account, order, source sequence, terminal status, cumulative filled quantity, report ID, nonce and as-of timestamp. The adapter returns a per-report trust receipt; the lifecycle transaction rechecks trust after acquiring the SQLite write lock before it can release any remaining reservation. The original signed envelope and receipt metadata are persisted atomically with the terminal report and budget release.

A new local audit cross-checks terminal-report identity digests, envelope SHA-256, receipt shape and the append-only terminal-confirmation event. A tampering test bypasses the SQLite update trigger, changes the persisted trust-registry version and confirms that the audit returns MISMATCH and locks the account. Legacy PAPER terminal reports without signed envelopes remain identifiable as legacy records, not production-authenticated evidence.

**Boundary:** this is local evidence-integrity checking, not a replacement for independent broker reconciliation, a separately operated trust service, trusted time, KMS/HSM key governance or WORM retention. The single-host SQLite lifecycle coordinator remains a reference implementation. Live trading remains disabled.


## 2026-12-23 — Late FILLS after authoritative cancellation: quarantine and risk re-hold

When an independently verified FILLS report arrives after an ORDERS cancellation has already committed, the coordinator does not silently discard the evidence or post it as an ordinary fill against a contradictory terminal state. In the same SQLite transaction it quarantines the report, locks the account for reconciliation, and re-holds the reservation's entire uncommitted risk remainder across ACCOUNT, ASSET and STRATEGY budget scopes. The reservation is marked UNKNOWN so the released capacity cannot be reused while the actual broker position and terminal report are reconciled. Already committed risk is not double-reserved. The lifecycle order remains terminal until an independently evidenced reconciliation workflow resolves the contradiction.

A regression test verifies that the late report remains quarantined, the account is locked, the accounting position is not falsely advanced, and the previously released risk capacity is re-held. The cancel-vs-fill multiprocess race test now distinguishes the two serializable outcomes: (a) fill commits first and the terminal cancel is rejected, or (b) cancel commits first and the subsequent fill is quarantined with UNKNOWN reservation and re-held risk. A zero-reserve assertion is valid only in the first outcome after full fill completion; it is unsafe in the second.

**Boundary:** re-holding risk is a conservative local containment measure, not proof of the final broker position and not permission to resume trading. Independent broker order/fill/position/cash reconciliation, a reviewed resolution record and separately authorized unlock remain mandatory. The account stays locked; no live broker connectivity or order authority is enabled.


### Follow-up — repeated late reports are idempotent

The quarantine path now treats the reservation's already re-held remaining amount as its per-order containment anchor. Further distinct, monotonically sequenced late FILLS reports are preserved as separate quarantine evidence, but only the shortfall between the target uncommitted reserve and the amount already held is added to hierarchical budgets. The cross-stream sequence fence now includes quarantined reports, preventing a later report from reusing a quarantined source sequence. Regression coverage sends two distinct late reports after cancellation and verifies two quarantined evidence rows but exactly one reserve re-hold event and no duplicate budget charge.


### Recovery activation boundary — importer remains disabled

The reconciliation-only missing-fill importer (`ReconciliationOnlyImporter`) is still a deliberately non-operational scaffold. It rejects every write and cannot resolve UNKNOWN orders, book quarantined fills, release reservations or unlock accounts. The existing `ReconciliationEngine` can compare independently authenticated ORDERS/FILLS/POSITIONS/CASH reports and the complete local ledger; if the quarantined broker fill is not yet reflected in the local books, that comparison must remain MISMATCH. The separate two-person unlock mechanism is reachable only after a fresh PASS run, an unchanged local-ledger fingerprint, current source trust and two distinct verified approvers. It must not be used to bypass the missing-fill resolution step.

Accordingly, late-fill containment is implemented and regression-tested, but end-to-end operational recovery is **not** complete. Production closure still requires a separately reviewed importer/coordinator with broker-native evidence verification, scope-bound dual authorization, durable nonce/stream-epoch fencing, WORM archival, atomic multi-ledger booking and independent full-account reconciliation. Until then, quarantine remains locked and the reservation remains UNKNOWN; no manual shortcut or live-trading activation is permitted.


### Reconciliation hard gate — unresolved quarantine and UNKNOWN reservations

The reconciliation engine now explicitly refuses PASS while any account-scoped `execution_report_quarantine` row remains unresolved or any reservation remains `UNKNOWN`, even if the latest four signed reports otherwise appear to match the currently booked local fills/positions/cash. This prevents a report snapshot that omits or has not yet incorporated a quarantined late fill from being used as a false clean bill of health or as the prerequisite for two-person unlock. The mismatch is persisted and the account remains locked. Resolution requires a separately reviewed evidence-to-ledger recovery coordinator; the disabled importer cannot clear quarantine or rewrite the ledger. Regression tests cover both a quarantined late fill and an UNKNOWN reservation.

### Additional G-002/G-014 review — source-stream isolation and verifier strictness

The reconciliation report selector now treats sequence numbers as source-stream scoped. When a four-book authoritative source policy is configured, each report type selects the latest report only from its pinned source; a valid but non-authoritative source with a much larger sequence can no longer eclipse the designated source's report. Foreign-source evidence remains stored but cannot become authoritative input. Regression coverage imports a non-authoritative ORDERS report with a very high sequence and verifies that the pinned four-book set still reconciles.

The evidence-verifier boundary now accepts only the literal boolean `True`. Truthy integers, strings or other objects are rejected. A verifier exception is treated as an authentication failure, the account is locked, and no report is persisted; backend exception details are not exposed through the public error.

### Additional G-014 review — unambiguous pre-trade review checks

The PAPER orchestration boundary now validates the immutable review-check tuple before interpreting it: every item must be a two-string tuple, every required check must appear exactly once, and unknown or duplicate names are rejected. This prevents dictionary last-write-wins behavior from allowing a duplicate PASS entry to mask an earlier FAIL entry in a forged review packet. The regression test recomputes the review digest and confirms rejection occurs before signature verification or order admission.

### Cloud validation — verifier and review-boundary hardening

GitHub Actions push run **#51339625624** and pull-request run **#51339629436** passed for commit `19100b05ad7a533916210cdb101a7faea9138faf`. The complete backend suite ran **760 tests** successfully; Python compilation, production wheel build, and wheel-content checks also passed. These checks validate the PAPER/reference package only and do not close the production broker, identity/KMS, multi-host fencing, missing-fill recovery, or live-trading release gates.



## 2026-12-23 — Research quality, family-wise ranking and consolidated CI acceptance

The research-only governance layer now includes an auditable dataset-quality evidence contract covering duplicate observations, missing required fields, invalid price/volume rows, timestamp regressions, future-available information, security-universe coverage, source lineage, point-in-time corporate actions and trading-calendar verification. Candidate ranking refuses missing quality evidence and blocks any failed gate.

Candidate ranking applies Benjamini-Hochberg false-discovery-rate adjustment across the complete predeclared strategy family. The caller must explicitly attest that failed and abandoned experiments have not been omitted; an incomplete family is rejected. Ranking also gates on PBO/CSCV, positive out-of-sample Sharpe, drawdown, sample size, PIT/survivorship/delisted coverage, nested walk-forward, label-overlap embargo and cost stress. The result is research-only and never executable.

A separate append-only research admission ledger requires two distinct authenticated approvers with the RESEARCH_APPROVER and RISK_APPROVER roles. Signatures are verified by an injected verifier; approvals bind candidate/version/artifact/evidence, time window and one-time nonce. This code is an admission contract, not a production identity provider or trust root.

The new GitHub Actions security/acceptance workflow installs the optional AkShare market-data dependency, checks dependency consistency, audits installed packages with pip-audit, runs the complete backend suite, compiles Python sources and builds/checks the production wheel. The earlier scan identified vulnerable runner-provided setuptools 79.0.1; the workflow now upgrades setuptools before scanning. The corrected run found no known vulnerabilities.

**Verified push acceptance at commit `f910b7dd13c88574a2f8c12843ad6008bfd2d8df`:**
- Archive validation workflow #51342040833: SUCCESS.
- Security and acceptance workflow #51342040601: SUCCESS.
- Complete backend suite: **774 tests passed**.
- Python compileall: SUCCESS.
- `pip check`: no broken requirements.
- `pip-audit --local`: no known vulnerabilities.
- Production wheel: `qiyun_a_share_quant-1.55.3-py3-none-any.whl`; 67 entries; test-only helpers excluded.

**Still not production-ready:** the quarantine/missing-fill importer remains deliberately disabled; there is no active atomic recovery coordinator to import verified late fills, resolve UNKNOWN reservations and unlock after full-account reconciliation. The current ledger transaction is single-host SQLite reference architecture, not multi-host HA. The existing AkShare adapter is a daily market-data adapter with mocked/contract tests; no authenticated real-time production feed has been validated. No named domestic broker sandbox, account, credentials, API contract or network route has been supplied, so no real broker sandbox connection or end-to-end broker test is claimed. Synthetic/PAPER tests cover atomic cash/position/budget posting, partial fills, replay, duplicate/conflicting reports, cancel races, late-fill quarantine/re-hold, crash rollback and reconciliation. Live trading remains disabled.


## 2026-12-23 — Immutable quarantine evidence retention

A further review found that quarantined execution reports previously retained the digest and selected identifiers but did not retain the complete canonical report payload and original broker-signed envelope in the quarantine record. This would make controlled recovery dependent on re-fetching the broker's original evidence.

The quarantine schema now migrates additively to retain:
- canonical serialized execution-report payload bytes;
- payload SHA-256, bound to the original report digest;
- exact broker-signed envelope bytes when present;
- a separate SHA-256 digest of the signed envelope.

All three quarantine write paths persist these fields atomically with the quarantine record and account lock. The internal PAPER audit verifies the payload and signed-envelope digests. The regression suite verifies byte-identical retention of a late-fill report and its signed envelope using an injected test verifier receipt.

This is an evidence-preservation improvement only. The importer remains disabled. No quarantined fill is booked, no UNKNOWN reservation is resolved, and no account is unlocked by this change. The next implementation must consume this preserved evidence through a separately reviewed atomic recovery coordinator, independent broker trust root, dual-control authorization, one-time nonce consumption, and full-account reconciliation. SQLite remains a single-host reference and does not satisfy production HA/WORM requirements.

**Verified code commit:** `86e638fc629c92798d0a138daf8c264f354993b0`
- Archive validation run #51343415491: SUCCESS.
- Security and acceptance run #51343415477: SUCCESS.
- Complete backend suite: **774 tests passed**.
- Compileall, wheel build, dependency consistency and pip-audit: SUCCESS.


## Additional non-broker recovery hardening — 2026-12-23

The generic recovery surface received two fail-closed improvements that do not require a vendor adapter:

- `ReconciliationImportScope` and `ReconciliationAuthorizationEnvelope` reject identity strings with leading/trailing whitespace or ASCII control characters; approver IDs are also length-bounded. This reduces ambiguous scope and approver identifiers before a future production identity verifier is invoked. Structural validation is not authentication.
- `backup_database` and `restore_database` now return a SHA-256 digest. Restore optionally pins the expected digest and rejects a mismatch before publication. No-overwrite publication uses an atomic same-directory hard link rather than a check-then-replace sequence, closing a destination-clobber race. The restore path fsyncs its containing directory after publication.
- Added 13 regression tests covering canonical identity fields, digest pinning, mismatch rejection, existing-target preservation and atomic no-clobber publication.

At source head `ed6db36e65bb4a66c75285d4ac2008d4c81f1630`; 787 backend tests passed, and archive validation, compilation, wheel build/content checks, dependency consistency and vulnerability scanning passed.

**Boundary:** these improvements do not implement broker evidence authentication, production key management, multi-host fencing, active fill recovery, UNKNOWN reservation resolution or account unlock. The importer remains disabled and production readiness remains blocked.


## Additional global research input hardening — 2026-12-23

The research intake and experiment queue now reject non-finite/non-positive timeout values and boolean/string lookalikes, reject ASCII control characters in discovery metadata, require canonical bounded tags, and fail runner results where `fold_count > observations`. Six new regression tests cover these boundaries.

Validation at `f3ecfc6737d31925eb7f700ede918c2607f3afae`: 793 backend tests passed; archive validation, compilation, production wheel build/content checks, dependency consistency and vulnerability scanning passed.

This does not certify the statistical correctness or independence of injected experiment runners, source data, or third-party strategy research. Research outputs remain non-executable and require human admission review.


## Additional strategy scorecard and research dossier hardening — 2026-12-23

The non-broker research review path now rejects boolean-as-number inputs, non-integer trade counts, non-finite metrics, invalid drawdown ranges, padded/control-character strategy IDs, invalid weight proposal arguments, and impossible zero-loss/overflow profit-factor cases. Zero-loss or overflowing profit factors are undefined and cannot trigger an upward research weight proposal.

Research dossiers now require literal booleans for all quality gates, finite non-boolean metrics, canonical unique evidence references and bounded canonical candidate identifiers. Nested A-share constraint mappings are copied into immutable snapshots so a frozen dataclass cannot be mutated through a retained caller-owned mapping. Review rejects unvalidated dossier objects.

At source head `8a310ed660c94456784922f1e0f8ce2651367910`, **810 backend tests passed** in push and pull-request acceptance workflows; compilation, wheel build/content checks, dependency consistency and pip-audit passed with no known vulnerabilities. Archive validation passed on the push workflow.

These are input-integrity and research-governance improvements only. They do not authenticate the underlying evidence or runner, validate statistical methodology independently, change production strategy weights, or grant execution permission. Human review and the separate two-person research admission process remain mandatory.


## Additional strategy scorecard and research dossier hardening — 2026-12-23

The strategy scorecard path now rejects boolean-as-number and non-integer trade counts, non-finite metrics, out-of-range drawdown, noncanonical strategy IDs and invalid weight-proposal inputs. A zero-loss sample no longer yields an infinite profit factor; overflowing ratios are treated as unavailable and cannot trigger an increase proposal.

The research dossier now validates literal boolean quality gates, finite numeric metrics, unique canonical evidence references and candidate IDs. Its A-share constraint mapping is copied into an immutable view after validation, preventing mutation of nested evidence after construction. The review function rejects unvalidated objects and continues to return non-executable research status only.

At source head `b35034756842af49f923c57caf66cbcb85ab5bcb`, **810 backend tests passed**; archive validation, compilation, production wheel build/content checks, dependency consistency and pip-audit passed in push and pull-request workflows. No known vulnerabilities were found.

These checks harden research evidence handling and metric edge cases. They do not prove strategy profitability, independent data truth, or production authorization.


## Additional numeric overflow and admission identity hardening — 2026-12-23

Dataset-quality ratios and research candidate probabilities/metrics now reject oversized integers and non-finite values as explicit validation errors. Walk-forward evaluation normalizes numeric inputs and rejects compounding overflow rather than producing invalid metrics. Research admission requires finite positive timeout values and canonical bounded candidate/version/approver/nonce identifiers without padding or control characters.

Seven new regression tests cover extreme numeric values, compounding overflow, timeout boundaries and approval identity normalization.

Verified at source head `b84247add4c30d59375ddd479015b96cf09b43f0`: 821 backend tests passed on both push and pull-request security/acceptance runs; archive validation passed on both push and PR; compileall, wheel build/content checks, dependency consistency and pip-audit passed with no known vulnerabilities.

These are defensive input-integrity improvements only. They do not authenticate the underlying evidence, establish independent statistical validation, or satisfy production trust, broker sandbox, recovery coordinator or multi-host HA requirements.


## Additional SQLite backup and trust/nonce identity hardening — 2026-12-23

SQLite read-only file URIs now use path-aware percent-encoding, and backup page/sleep parameters are validated before destination filesystem access. Signed broker-envelope identity fields and timestamps, as well as durable nonce namespace/nonce values, reject noncanonical whitespace and control characters. Four regression tests cover these boundaries.

At source head `b84247add4c30d59375ddd479015b96cf09b43f0`, 821 backend tests passed; archive validation, compileall, wheel build/content checks, dependency consistency and pip-audit passed in both push and PR workflows.

This is generic trust-contract and local database-recovery hardening only. It does not establish a broker connection, authenticate a production trust registry, provide production key lifecycle, or enable the reconciliation importer.


## Additional SQLite recovery and broker-trust boundary hardening — 2026-12-23

At source head `b84247add4c30d59375ddd479015b96cf09b43f0`, the non-broker recovery surface received further defensive checks:

- SQLite read-only file URIs are generated with proper URI encoding to handle reserved filename characters.
- Backup page count is a positive integer and sleep interval is a finite non-negative real; bool, string, negative, non-finite and oversized values fail before filesystem work.
- Directory fsync failures are surfaced after atomic publication on platforms that support directory fsync, rather than being silently ignored.
- Broker-signed envelope identifiers and timestamps, as well as durable nonce namespace/value fields, reject padding and ASCII control characters.
- Four new regression tests cover URI-significant filenames, parameter boundaries and canonical trust/nonce identifiers.

All four current-head push and PR workflows passed: security/acceptance #51348314670 and #51348321754; archive validation #51348314692 and #51348321673. The complete backend suite passed **821 tests**. Python compileall, dependency consistency, pip-audit, production wheel build and wheel-content validation passed; no known vulnerabilities were found.

**Scope boundary:** These changes harden local PAPER/reference recovery and the shape of future trust-boundary inputs. They do not supply production KMS/HSM, authenticated identity, WORM storage, broker trust registry, multi-host fencing or an operational missing-fill recovery coordinator. The importer remains disabled; UNKNOWN reservations and quarantine remain locked until an independently reviewed coordinator and production controls exist.


## Execution evidence and accounting ledger input hardening — 2026-12-23

At source head `721a621ba0e563cda17733695b8adb6cff853303`:

- Execution-report identity fields, decimal strings and optional signed-envelope bytes are now strictly validated for canonical shape, control characters and bounded size.
- The booking-side quantity must be a positive non-boolean integer. Both report and requested execution timestamps must be timezone-aware and compare as UTC instants.
- A receipt-returning verifier must produce a non-null receipt; the legacy verifier path continues to require literal boolean `True`.
- PAPER accounting-ledger connection timeout is finite, positive, bounded to 300 seconds, and applied consistently to SQLite connection and busy timeout. Account IDs reject control characters.
- Nine regression tests cover these boundaries.

Push and PR security/acceptance plus archive-validation workflows all passed: #51349415779, #51349415835, #51349430662 and #51349430562. Both security/acceptance runs passed **830 backend tests**. Compileall, dependency consistency, pip-audit, wheel build/content validation and archive integrity passed; no known vulnerabilities were found.

These are PAPER/reference input-contract improvements only. They do not provide broker-native cryptographic verification, production identity, WORM retention, distributed transaction fencing or the missing-fill recovery coordinator.


## 2026-12-23 — Cross-ledger execution detail audit

At source head `c35ebb999eeeea62671f18aada7a615ee005bd37`, the immutable unified fill receipt now binds the booked price, fees and execution timestamp. The internal account audit compares those exact fields against the accounting fill row, detecting post-commit tampering that the previous quantity/security/direction comparison did not cover. A regression test mutates the accounting price after a successful fill and confirms the audit reports MISMATCH and locks the account.

All four current-head workflows passed: push security/acceptance #51350639942, push archive validation #51350639928, PR security/acceptance #51350651252 and PR archive validation #51350651225. The complete backend suite passed **831 tests** in both security/acceptance workflows; compileall, pip check, pip-audit (no known vulnerabilities), production wheel build/content validation (67 entries) and archive validation passed.

This strengthens internal PAPER accounting consistency only. It is not independent broker reconciliation and does not implement quarantined-fill recovery. The importer remains disabled; UNKNOWN reservations and quarantine remain locked.


## Read-only quarantined-fill recovery planning — 2026-12-23

At source head `be437adaf249272ccbcc184c801899e952aba088`, a fail-closed recovery planner was added. It opens the PAPER SQLite database read-only/query-only and creates a deterministic immutable plan; it never writes to a ledger or changes quarantine state.

- The planner verifies the exact canonical execution-report payload against its stored SHA-256 digest and request scope, including account/order/source/execution ID/source sequence/cumulative quantity and the fill's quantity, instrument, side, price, fees and timezone-aware execution time.
- The exact retained broker-signed envelope bytes and digest must pass an injected independent broker-evidence verifier. A full-account broker snapshot must pass an independent verifier and return a receipt bound to snapshot digest, broker source, key ID, trust-registry version and verification time.
- Snapshot validation requires cash, positions, orders, open orders, fees, reservations and risk budgets, and checks freshness, account/source identity, stream namespace/id/epoch, unique positions and order cumulative fill consistency.
- A read-only cross-ledger fingerprint covers accounting accounts/lots/fills, lifecycle orders/events, budget limits/events/reservations/releases/fills, execution evidence, quarantine/resolution records and risk-control locks/events.
- The canonical dual-approval payload now includes `recovery_plan_digest`, bound to the quarantine evidence, original signed envelope, broker snapshot and verification receipt, ledger fingerprint and impact preview. The planner checks nonce replay state read-only and does not consume the nonce.
- The immutable plan and preview are always non-executable. No fill is booked, no reservation is released, no resolution receipt is written, and no lock is cleared.
- Thirteen regression tests cover complete synthetic evidence, missing/rejected verifiers, cross-account scope, tampering, incomplete/stale/duplicate snapshots, approval digest binding, nonce replay/non-consumption, immutable preview and read-only invariants.

All four current-head workflows passed: push security/acceptance #51353007208, push archive validation #51353007027, PR security/acceptance #51353024996 and PR archive validation #51353025017. Both security/acceptance runs passed **844 backend tests**. Compileall, dependency consistency, pip-audit (no known vulnerabilities), production wheel build/content validation (68 entries) and archive validation passed.

**Production boundary remains unchanged:** this is not a recovery coordinator. The importer remains disabled; UNKNOWN reservations and quarantined fills remain locked. Local SQLite trust/archive/nonce adapters do not provide production KMS/HSM, authenticated approver identities, WORM retention, multi-host fencing/HA or an atomic multi-ledger recovery commit. No live broker trust root or real broker snapshot was used.


## Additional read-only recovery-plan consistency hardening — 2026-12-23

Source head `e1a47522fc50b84159dddef95c9d3428e2652c6c` adds:
- One SQLite read transaction snapshot for all quarantine and ledger reads in a recovery plan.
- Canonical row sorting independent of SQLite `rowid`, including WITHOUT ROWID table compatibility.
- Explicit blockers when required ledger tables or account-link keys are missing.
- Fail-closed handling of non-finite floats and unsupported SQLite value types in ledger fingerprint material.
- Recursive immutability for nested impact-preview mappings.

One additional regression test was added; nested preview immutability is also asserted. All four workflows passed on that source head: push security/acceptance #51354066052, push archive validation #51354066210, PR security/acceptance #51354086881 and PR archive validation #51354086631. Both security/acceptance runs passed **845 tests**. Compileall, pip check, pip-audit (no known vulnerabilities), wheel build/content verification (68 entries) and archive validation passed.

This remains read-only planning only. No recovery commit, nonce consumption, ledger posting, reservation release, quarantine resolution or account unlock is implemented.


## Broker snapshot sequence and lineage fencing — 2026-12-23

At source head `5affbb5840189cc44c394b49de1fde4ac6a5dc61`, the read-only recovery planner additionally requires a positive integer broker snapshot source sequence and a canonical, duplicate-free source-lineage list containing the requested broker source. The snapshot sequence must be at least the quarantined report's source sequence. Verified sequence and lineage are included in the immutable preview and therefore the approval-scope digest.

A regression test covers stale sequence, missing lineage and unrelated lineage. All four workflows passed: push security/acceptance #51354617632, push archive validation #51354617864, PR security/acceptance #51354632875 and PR archive validation #51354632747. Both security/acceptance runs passed **846 backend tests**. Compileall, dependency consistency, pip-audit, wheel build/content validation (68 entries) and archive validation passed; no known vulnerabilities were found.

The planner remains read-only and non-executable. Production broker trust registry, KMS/HSM, authenticated human identity, WORM storage and multi-host fencing remain blockers.


## Cross-ledger consistency and recovery snapshot reconciliation — 2026-12-23

At implementation head `09e93120c914aaa192e926d0e394a32ecab52db0`, read-only recovery planning now independently checks:

- Fill-ID parity across accounting, lifecycle, risk-budget and unified commit books.
- Fill quantity/security/side, risk amount, order/reservation linkage and immutable commit monetary fields.
- Per-order cumulative fill quantities.
- Reservation committed/remaining arithmetic and account/asset/strategy budget-tier aggregates; UNKNOWN reservations remain explicit blockers.
- Cash reconstruction from initial cash plus every buy/sell notional and fee.
- Position reconstruction from all accounting fills versus remaining FIFO lots, including lot-to-BUY-fill lineage.
- Broker snapshot cash/positions versus the local account state plus the quarantined fill's projected effect.
- Accounting append-only events in the canonical ledger fingerprint.

Regression coverage includes orphan accounting fills and broker cash/position mismatch. All four CI workflows passed on the same source head: push security/acceptance #51356283243, push archive validation #51356283104, PR security/acceptance #51356295084 and PR archive validation #51356295049. Both security/acceptance runs passed **848 backend tests**; compileall, dependency consistency, pip-audit, wheel content verification (68 entries) and archive validation passed.

**Limit:** this audit is read-only and depends on the correctness of the local PAPER ledger and normalized broker snapshot contract. It is not an independent production reconciliation service, atomic recovery commit, distributed transaction, or broker certification.


## Broker order-image and accounting-event chain hardening — 2026-12-23

At implementation head `117d418c77c35b2d61756a38695968504771ff0a`, recovery planning now validates broker open orders as an exact subset of the full orders image, rejects duplicate/malformed order identifiers and duplicate rows across broker order/fee/reservation/risk-budget collections, and checks the target order's filled quantity against local lifecycle fills plus the quarantined fill. If a local lifecycle account exists, the target order must exist and match broker instrument, side and total quantity.

The cross-ledger audit also validates the unique ACCOUNT_OPENED event against initial cash, each UNIFIED_FILL_POSTED event against its accounting fill and unified commit receipt, and the sequential cash-before/cash-after chain through to the recorded account cash. A tampered account-opening event regression test was added.

All four workflows passed on this exact implementation head: push security/acceptance #51357982353, push archive validation #51357982430, PR security/acceptance #51358003208 and PR archive validation #51357997733. Both security/acceptance runs passed **852 backend tests**; compileall, dependency consistency, pip-audit, wheel content verification (68 entries) and archive validation passed.

These checks remain local reference/PAPER controls using injected verifiers. They do not establish production broker trust, complete semantic reconciliation of broker fee/reservation/risk-budget schemas, atomic recovery commit, distributed coordination or production identity controls.


## Atomic recovery transaction manifest — 2026-12-23

Implementation head `860533d16848fe8952b3ec666d3b3f75480dddcf` adds `reconciliation_commit_protocol.py`, a pure immutable proposal builder derived from the read-only `RecoveryPlan`. It enumerates the intended all-ledger transaction write set and explicit atomicity/idempotency/fencing/revalidation/nonce-consumption/unlock invariants. It has no database handle or SQL writer, does not consume a nonce, and cannot resolve quarantine or release a reservation. `reject_commit_attempt()` always raises.

The proposal is a design artifact only, not an implemented coordinator. Its nonce entry now names the existing `reconciliation_consumed_nonces` table; the proposed `recovery_commit_receipts` table does not yet exist and must not be mistaken for a deployed store. In particular, the target receipt/nonce write set is not evidence that production receipt storage or production nonce infrastructure has been implemented. Production broker trust, KMS/HSM, independently authenticated approver identities, WORM, multi-host fencing/HA and independent post-recovery full-account review remain unimplemented. The account remains locked and UNKNOWN reservations remain held.

At this exact implementation head, all four GitHub Actions workflows passed: push security/acceptance #51360267216, push archive validation #51360267310, PR security/acceptance #51360289292 and PR archive validation #51360289128. Both security/acceptance runs passed **854 tests**; compileall, dependency consistency, pip-audit, production wheel verification (69 entries) and archive validation passed.



## Latest research admission hardening and acceptance — 2026-12-23

Source head: `7f0e0ff18ac7de66b8676a59e86849d523484691`.

Research admission now rejects a ranking reused for a modified candidate, validates ranking/candidate metric binding, and independently rechecks candidate-local quality and bias gates before admission. Two regression tests cover stale ranking reuse and forged eligible rankings for a candidate failing point-in-time controls.

Verification at this exact source head:
- Security/acceptance push run #51361555305: SUCCESS; 856 backend tests passed.
- Archive validation push run #51361555485: SUCCESS.
- Python compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel-content verification: PASS.
- No known dependency vulnerabilities reported.

This does not independently prove that the caller's multiple-testing family attestation is complete or authenticate the underlying data/research source. It grants no execution rights.

Unchanged production blockers: atomic missing/late-fill recovery coordinator; production broker trust and authenticated human identity; KMS/HSM and WORM; multi-host transaction fencing/HA; independently reviewed full-account reconciliation and separate dual-control unlock; approved domestic broker sandbox and real-time market-data validation. PAPER mode and the live trading gate remain closed.



## Strict research ranking evidence typing — 2026-12-23

Source head `96a792b168bd383da66f4ca7bdf5110f21f912c6` adds literal-boolean checks for ranking eligibility/executability, tuple/string validation for blockers, and finite non-boolean numeric validation for PBO, out-of-sample Sharpe and adjusted p-value. Two regression tests were added.

Current-head validation:
- Push security/acceptance #51362171857: SUCCESS; 858 backend tests passed.
- Pull-request security/acceptance #51362178721: SUCCESS.
- Push archive validation #51362172034 and PR archive validation #51362178729: SUCCESS.
- Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel verification: PASS; no known vulnerabilities reported.

This is research-admission input hardening only. It does not prove the completeness of a strategy-family multiple-testing manifest or authenticate external research data. No execution permission is granted. The recovery importer remains disabled; broker trust, KMS/HSM, WORM, multi-host fencing/HA and independent production release approval remain blockers.

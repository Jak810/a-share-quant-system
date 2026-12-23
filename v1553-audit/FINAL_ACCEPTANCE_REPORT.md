# V1.55.3 Consolidated Acceptance Report

**Report date:** 2026-12-23  
**Repository:** `Jak810/a-share-quant-system`  
**Review branch:** `release/v1.55.3`  
**Acceptance-tested source head:** `db4483135c7c6ff805577157a0704047eef90a6d`  
**Delivery status:** PAPER/reference candidate; production release blocked.

## 1. Executive result

The reviewed code passed the consolidated GitHub Actions acceptance at the code commit above. This is not a production deployment or broker-sandbox acceptance. The system remains PAPER-only, and the live trading gate must remain closed.

## 2. Acceptance matrix

| Area | Result | Evidence / remaining boundary |
|---|---|---|
| Atomic cash, position, budget and order posting | PASS — single-host reference | Unified fill coordinator uses one SQLite transaction; rollback, process-crash, replay, multiprocess and partial-fill tests pass. Not a distributed transaction. |
| Dual-person approval | PASS — PAPER/research contracts | PAPER review requires independently verified human approval; research admission requires distinct research and risk approvers, signed scope, expiry and one-time nonce. Production identity/KMS is not supplied. |
| Exception containment and reconciliation | PARTIAL — read-only recovery planning added | UNKNOWN, cancel/fill races and late fills are quarantined, risk re-held and account-locked. A read-only recovery planner validates retained evidence, signed-envelope bytes, independently verified broker snapshots, scope-bound approvals and nonce replay state; it cannot book fills, consume nonces, release reservations or unlock accounts. |
| Dataset quality | PASS — evidence contract | Checks duplicate rows, missing required fields, invalid OHLCV, timestamp regressions, future-available data, security coverage, source lineage, point-in-time corporate actions and trading calendar. Evidence must be populated by a trusted ingestion/validation process. |
| Look-ahead and survivorship controls | PASS — research gates | PIT, survivorship-free and delisted coverage are mandatory; future information and timestamp regressions block eligibility. |
| Multiple testing and strategy ranking | PASS — research screening | Benjamini-Hochberg FDR correction over a caller-attested complete predeclared family; PBO/CSCV, nested walk-forward, embargo, out-of-sample, drawdown, sample-size and cost-stress gates. Omitting failed experiments invalidates the correction. |
| Human research admission | PASS — research-only | Append-only admission record; two distinct signed roles; candidate/version/artifact/evidence binding; expiry and nonce replay prevention. No execution rights are granted. |
| Consolidated tests / compile / package | PASS | 854 backend tests; compileall; archive checksum/integrity and safe extraction; production wheel build and test-helper exclusion. |
| Dependency and security checks | PASS | `pip check` reports no broken requirements; `pip-audit --local` reports no known vulnerabilities after upgrading runner setuptools. |
| Domestic market data | PARTIAL | AkShare daily provider and contract tests exist; optional dependency installation is included in CI. No authenticated real-time production data feed, licensing approval or production service validation is claimed. |
| Domestic broker sandbox | NOT RUN — external prerequisite | No broker/vendor, sandbox account, credentials, API documentation, approved network route or test environment was provided. No real broker connection was attempted or claimed. |

## 3. Verified CI evidence

- Push security/acceptance: [#51360267216](https://github.com/Jak810/a-share-quant-system/actions/runs/51357982353) — SUCCESS.
- Push archive validation: [#51360267310](https://github.com/Jak810/a-share-quant-system/actions/runs/51357982430) — SUCCESS.
- Pull-request security/acceptance: [#51360289292](https://github.com/Jak810/a-share-quant-system/actions/runs/51358003208) — SUCCESS.
- Pull-request archive validation: [#51360289128](https://github.com/Jak810/a-share-quant-system/actions/runs/51357997733) — SUCCESS.
- Backend tests: **854 passed** in both security/acceptance runs.
- Python compilation: SUCCESS.
- Dependency consistency: SUCCESS.
- Dependency vulnerability scan: **No known vulnerabilities found**.
- Production wheel: `qiyun_a_share_quant-1.55.3-py3-none-any.whl`, 68 entries; test-only helpers excluded.

The acceptance-tested source head above passed both push and pull-request workflows. Documentation-only follow-up commits are separately revalidated by the same CI gates.

## 4. Order and recovery scenarios covered by PAPER tests

The test suite includes:
- Atomic multi-ledger fill posting and rollback when cash/evidence writes fail.
- Exactly-once fill replay and conflicting payload rejection.
- Partial fills, cancel-pending partial fills and reservation remainder handling.
- UNKNOWN-order budget freeze and prevention of accidental budget release.
- Late fill after cancellation: quarantine, account lock and risk re-hold.
- Concurrent fill/cancel and terminal-report races.
- Simulated process crash mid-transaction and all-ledger rollback/recovery.
- Independent reconciliation, stale/duplicate/out-of-order report rejection and two-person unlock gates.

These are deterministic local/PAPER tests with injected verifiers and synthetic evidence. They do not prove production broker interoperability.

## 5. Quarantine evidence hardening — 2026-12-23

The late/conflicting-fill quarantine now retains the complete canonical execution-report payload, its SHA-256 digest, the exact original broker-signed envelope bytes when supplied, and a separate digest of those signed bytes. Existing SQLite databases are migrated additively. All three quarantine paths (non-monotonic source sequence, duplicate execution identity/nonce, and fill after confirmed cancellation) write the evidence in the same transaction as the quarantine and account lock. The internal audit checks payload and signed-envelope digests. Regression coverage verifies byte-identical evidence retention for a late fill with an injected PAPER verifier receipt.

This closes an evidence-retention gap; it does **not** activate the recovery importer, book a quarantined fill, resolve an UNKNOWN reservation, or unlock an account. Quarantine remains unresolved and reconciliation remains fail-closed until the independently reviewed atomic recovery coordinator and production trust controls exist.

## 6. Non-broker recovery hardening — 2026-12-23

Two additional fail-closed improvements were added and validated without a broker dependency:

- Recovery authorization identity fields now reject leading/trailing whitespace, control characters and overlong approver identifiers. This prevents ambiguous structural identity strings before any future trust-provider verification. It is **not** proof of identity, role separation or authorization.
- SQLite backup and restore results now include SHA-256 digests. Restore can require an expected digest and rejects a mismatch before publishing a restored database. No-overwrite publication uses an atomic create-if-absent hard link to prevent an exists/replace race from clobbering an existing backup or restore target. Restore also fsyncs the containing directory after atomic publication.
- New regression coverage: six canonical-identity tests and seven backup/restore digest and no-clobber tests.

Validation at the acceptance-tested source head: **821 backend tests passed**; archive validation, Python compilation, wheel build/content validation, dependency consistency and pip-audit passed. pip-audit reported no known vulnerabilities.

These changes improve generic PAPER/reference recovery safety. They do **not** enable ReconciliationOnlyImporter, authenticate a real broker, book quarantined fills, resolve UNKNOWN reservations, or unlock accounts.

## 7. Global research input and metric hardening — 2026-12-23

The non-broker research queue received additional fail-closed validation:

- Research queue and discovery inbox timeouts must be finite positive real numbers; booleans, strings, NaN, infinities and non-positive values are rejected.
- Discovery metadata rejects ASCII control characters; tags must be trimmed, control-free and length-bounded.
- Experiment runner output is rejected when the declared fold count exceeds the observation count, preventing an internally impossible research result from being marked successful.
- Six new regression tests cover invalid timeout values, metadata/tag validation and runner metric consistency.

At source head `f3ecfc6737d31925eb7f700ede918c2607f3afae`, **793 backend tests passed**. Archive validation, compilation, wheel build/content checks, dependency consistency and pip-audit passed; no known vulnerabilities were found.

These controls strengthen research input integrity and result sanity only. They do not establish statistical validity of third-party runner outputs, independent dataset truth, production identity or trading permission.

## 8. Strategy scorecard and research dossier hardening — 2026-12-23

The non-broker strategy-review path received additional fail-closed input and immutability controls:

- Strategy scorecards reject boolean-as-number fields, non-integer trade counts, non-finite metrics, invalid drawdown ranges, padded/control-character strategy identifiers and invalid weight-proposal inputs.
- A zero-loss sample no longer produces an infinite profit factor that could justify an automatic research-weight increase. Overflowing profit-factor ratios are treated as undefined and cannot increase a proposed weight.
- Research dossiers require literal booleans for every quality gate, finite non-boolean numeric metrics, canonical unique evidence references, and valid candidate identifiers.
- A-share constraint mappings are defensively snapshotted and made immutable after validation; review requires a validated dossier instance.
- Added regression coverage for invalid numeric types, identity ambiguity, zero-loss/overflow profit factors, non-mutable nested evidence and non-executable human-review status.

At source head `b84247add4c30d59375ddd479015b96cf09b43f0`, **821 backend tests passed** in both push and pull-request security/acceptance workflows. Python compilation, production wheel build/content validation, dependency consistency and pip-audit passed; no known vulnerabilities were found. Archive validation passed in both push and pull-request workflows, including PR run [#51348321673](https://github.com/Jak810/a-share-quant-system/actions/runs/51348321673).

These checks improve input integrity and prevent pathological metrics from distorting research suggestions. They do not prove strategy profitability, statistical validity, data-source truth or production identity. Strategy weight proposals remain research-only and never change production weights.

## 9. Research numeric overflow and admission identity hardening — 2026-12-23

Additional non-broker fail-closed checks were added across dataset quality, strategy ranking/admission and walk-forward evaluation:

- Dataset-quality ratios and research candidate probabilities/metrics now convert overflow, malformed and non-finite numeric values into explicit validation failures instead of leaking runtime conversion errors.
- Walk-forward inputs are normalized through finite-real validation; compounding equity is checked after each period and rejects overflow rather than returning invalid metrics.
- Research admission timeouts must be finite positive real values; booleans, strings, NaN, infinities, zero, negatives and oversized integers are rejected.
- Candidate/version identifiers, approver IDs and nonces must be canonical, bounded and free of padding/control characters before signature verification and admission persistence.
- Seven new regression tests cover extreme numeric values, compounding overflow, timeout boundaries and approval identity normalization.

**Verified source head:** `b35034756842af49f923c57caf66cbcb85ab5bcb`.
- Push security and acceptance run #51348314670: SUCCESS.
- Push archive validation run #51348314692: SUCCESS.
- Pull-request security and acceptance run #51348321754: SUCCESS.
- Pull-request archive validation run #51348321673: SUCCESS.
- Complete backend suite: **817 tests passed** in both push and PR security workflows.
- Python compileall, production wheel build/content checks, dependency consistency and pip-audit: SUCCESS; no known vulnerabilities found.

These checks strengthen numeric and identity input handling. They do not prove source data truth, independent statistical validity, broker identity, production trust, or live trading readiness.

## 10. SQLite backup and trust/nonce identity hardening — 2026-12-23

Additional recovery and trust-boundary safeguards were added without selecting or connecting a broker:

- SQLite read-only connections now build file URIs with proper percent-encoding, so filenames containing `#`, `?` or `%` cannot be misinterpreted as URI fragments or query parameters.
- Backup `pages` and `sleep` parameters are strictly typed and bounded by validity checks; malformed or overflowing values are rejected before destination filesystem access.
- Directory fsync errors after atomic publication are no longer suppressed on supported platforms; uncertain durability is reported as a recovery failure rather than success.
- Broker-signed envelope fields and timestamps, plus durable nonce namespaces and nonce values, reject noncanonical padding/control characters before trust or replay checks.
- Four new regression tests cover URI-significant filenames, backup argument boundaries, signed-envelope identity/timestamps and durable nonce identity.

At source head `b84247add4c30d59375ddd479015b96cf09b43f0`, **821 backend tests passed** in push and pull-request workflows. Archive validation, compileall, production wheel build/content checks, dependency consistency and pip-audit passed; no known vulnerabilities were found.

The broker-trust changes validate the generic signed-evidence contract only; they do not connect to a broker or prove any real broker trust registry/key lifecycle.

## 11. Execution evidence and accounting ledger boundary hardening — 2026-12-23

At source head `721a621ba0e563cda17733695b8adb6cff853303`, two additional non-broker trust/input boundaries were tightened:

- Execution-report identity fields (account, source, broker execution, order, instrument, side, nonce and signature text) must be canonical, bounded and free of leading/trailing whitespace and ASCII control characters.
- Report and booking decimal strings reject padding/control characters; the requested booking quantity must be a positive integer and cannot be a boolean.
- Both reported and requested execution timestamps must be timezone-aware and are compared as UTC instants, avoiding naive-time comparison errors.
- Optional exact signed-envelope bytes are type-checked and bounded to 1–65,536 bytes when present.
- Receipt-returning verifiers retain a strict non-null receipt gate; the legacy verifier path still requires literal `True`.
- Persistent PAPER accounting-ledger SQLite timeout now requires a finite positive value no greater than 300 seconds and is actually applied to connection and busy-timeout settings. Account identifiers reject ASCII control characters.
- Nine new regression tests cover these execution-evidence and accounting-ledger boundaries.

**Current-head CI evidence:**
- Push security/acceptance #51349415779 — SUCCESS.
- Push archive validation #51349415835 — SUCCESS.
- Pull-request security/acceptance #51349430662 — SUCCESS.
- Pull-request archive validation #51349430562 — SUCCESS.
- Complete backend suite: **830 tests passed** in both push and pull-request security/acceptance workflows.
- Python compileall, dependency consistency, pip-audit, production wheel build/content validation and archive integrity passed; no known vulnerabilities were found.

These changes harden validation contracts only. They do not add broker-native cryptographic verification, production identity, distributed atomicity, or an operational quarantine-recovery coordinator.

## 12. Cross-ledger execution detail audit — 2026-12-23

At source head `c35ebb999eeeea62671f18aada7a615ee005bd37`, the unified fill receipt now stores the exact booked price, fees and execution timestamp. The internal account audit cross-checks those fields against the accounting fill row, in addition to its existing order/quantity/security/direction, budget, cash/position, quarantine and evidence checks. This closes a gap where a post-commit mutation of accounting price/fees/time could evade the prior cross-book comparison.

A regression test mutates the accounting price after a successful fill and verifies that the audit reports MISMATCH and locks the account. Complete backend suite: **831 tests passed** in both push and PR security/acceptance workflows. Compileall, pip check, pip-audit (no known vulnerabilities), production wheel build/content validation (67 entries) and archive validation all passed.

This is an internal PAPER ledger-consistency improvement, not independent broker reconciliation and not a recovery coordinator. The importer remains disabled; UNKNOWN reservations and quarantined fills remain locked.

## 13. Read-only quarantined-fill recovery planning — 2026-12-23

At source head `be437adaf249272ccbcc184c801899e952aba088`, a non-operational recovery planner was added. It opens the PAPER database in SQLite read-only/query-only mode and produces a deterministic, immutable `RecoveryPlan`; it does not modify any ledger or quarantine record.

- Validates the canonical quarantined execution-report payload bytes against both stored SHA-256 values and the request scope; checks account, order, source, broker execution ID, source sequence, cumulative quantity, fill quantity, instrument, side, positive finite price, nonnegative finite fees and timezone-aware execution time.
- Verifies the exact retained signed-envelope bytes and digest through an injected broker-evidence verifier. Requires an independently verified broker account snapshot with a receipt bound to the snapshot digest, broker source, key ID, registry version and verification time.
- Requires full snapshot coverage of cash, positions, orders, open orders, fees, reservations and risk budgets; validates freshness, account/source identity, stream namespace/id/epoch, unique positions and matching order cumulative fills.
- Computes a cross-ledger fingerprint spanning accounting cash/lots/fills, orders/events, risk budgets/reservations/releases, execution evidence, quarantine/resolution records and risk-control locks/events. Returns a read-only impact preview.
- The signed dual-approval payload now includes `recovery_plan_digest`, bound to the exact quarantine evidence, signed envelope, broker snapshot/verification receipt, ledger fingerprint and impact preview. The planner inspects nonce replay state without consuming the nonce; actual consumption is reserved for a future atomic commit.
- The plan and impact preview are immutable and always `executable=False`. No fill is booked, no UNKNOWN reservation is released, no quarantine resolution is recorded, and no reconciliation/risk lock is cleared.
- Thirteen new regression tests cover complete synthetic evidence, missing/rejected verifiers, cross-account scope, payload tampering, incomplete/stale/duplicate snapshots, approval digest mismatch, nonce replay/non-consumption, immutability and read-only behavior.

All four current-head workflows passed: push security/acceptance #51353007208, push archive validation #51353007027, PR security/acceptance #51353024996 and PR archive validation #51353025017. Both security/acceptance runs passed **844 backend tests**; compileall, dependency consistency, pip-audit (no known vulnerabilities), production wheel build/content validation (68 entries) and archive validation passed.

**Boundary:** This is a planning and evidence-validation surface only. The importer remains disabled. The SQLite nonce/archive implementations are single-host reference adapters, not production KMS/HSM, authenticated identity, WORM, multi-host fencing or an atomic recovery coordinator. No real broker snapshot or production trust root was supplied or tested.


## 15. Cross-ledger recovery audit and broker-state matching — 2026-12-23

At source head `09e93120c914aaa192e926d0e394a32ecab52db0`, the read-only recovery planner now performs a cross-ledger consistency audit before considering recovery evidence:

- Accounting fills, lifecycle fills, budget fills and unified commit receipts must have identical fill-ID sets.
- Fill quantity, instrument, side, risk amount, order association, reservation association, and immutable commit price/fees/execution time are cross-checked.
- Per-order filled quantity must equal the sum of lifecycle fill details.
- Reservation committed amounts must equal posted budget fills; remaining/committed totals, UNKNOWN state and account/asset/strategy budget-tier aggregates are checked.
- Accounting cash is reconstructed from initial cash and all BUY/SELL gross values and fees.
- Position quantities are reconstructed from accounting fills and independently compared with the remaining FIFO lot inventory; every lot must link to a valid BUY fill.
- The broker snapshot cash and positions must equal the local ledger state plus the quarantined fill's projected impact. Mismatch blocks the plan.
- `accounting_events` is included in the canonical ledger fingerprint.

Two recovery-plan tests were added for orphan cross-ledger fills and broker cash/position matching; the position-mismatch assertion is also covered. All four workflows passed on this exact source head: push security/acceptance #51356283243, push archive validation #51356283104, PR security/acceptance #51356295084 and PR archive validation #51356295049. Both security/acceptance jobs passed **848 backend tests**. Compileall, pip check, pip-audit (no known vulnerabilities), production wheel build/content verification (68 entries) and archive validation passed.

This remains a read-only, fail-closed planner. It does not post a recovery fill, consume an authorization nonce, release risk reservations, resolve quarantine or unlock an account. Production trust roots, KMS/HSM, authenticated approver identities, WORM storage, multi-host fencing and a real broker sandbox remain external release blockers.

## 16. Production blockers — release must remain closed

1. Implement and independently review the atomic missing/late-fill recovery coordinator across orders, fills, cash, positions, lots, fees, reservations and every budget tier.
2. Integrate broker-native signed evidence, source/account trust registry, revocation, durable nonce and stream-epoch fencing, immutable/WORM evidence storage, KMS/HSM and authenticated distinct human identities.
3. Provide multi-host transaction serialization/fencing, HA database, failover and crash-recovery acceptance. SQLite remains single-host reference only.
4. Select a domestic broker and provide its approved sandbox endpoint, API contract, test account and credentials through an approved secret channel. Then run reconnect, duplicate callback, delayed fill, partial fill, cancel/fill race, order rejection and full cash/position reconciliation tests against that sandbox.
5. Validate an approved domestic production market-data source, entitlements/licensing, freshness, corporate-action adjustments, PIT history and outage behavior.
6. Perform independent production readiness review and explicit human release approval.

**No broker orders, production credentials, production deployment, automatic strategy promotion or live trading were enabled by this work.**


## 17. Broker order-image and accounting-event chain hardening — 2026-12-23

At source head `117d418c77c35b2d61756a38695968504771ff0a`, the read-only recovery planner now requires the broker `open_orders` collection to be an exact subset of the full `orders` image, rejects duplicate/malformed order identifiers and duplicate rows in the order/fee/reservation/risk-budget collections, and requires the broker target order's filled quantity to equal known local lifecycle fills plus the quarantined fill (or the quarantined report's cumulative quantity when no local account ledger exists). When a local lifecycle account exists, the target order must also exist locally and match instrument, side and total quantity.

The accounting cross-ledger audit now validates the unique ACCOUNT_OPENED event against initial cash, validates each UNIFIED_FILL_POSTED event against the accounting fill and unified commit receipt, and reconstructs the sequential cash-before/cash-after chain through to the current account balance. A tampered account-opening event regression test was added.

All four workflows passed on this exact source head: push security/acceptance #51357982353, push archive validation #51357982430, PR security/acceptance #51358003208 and PR archive validation #51357997733. Both security/acceptance runs passed **852 backend tests**. Compileall, pip check, pip-audit (no known vulnerabilities), production wheel build/content verification (68 entries) and archive validation passed.

The planner remains read-only and fail-closed; it does not post missing fills, consume nonces, release reservations or unlock accounts.


## 18. Atomic recovery transaction manifest — 2026-12-23

At source head `860533d16848fe8952b3ec666d3b3f75480dddcf`, a new pure, immutable recovery-commit protocol module derives a deterministic proposal from the read-only recovery plan. The proposal explicitly enumerates the intended atomic write set across accounting fills/events/lots/cash, lifecycle fills/orders/events, fee-bearing fill records, reservation and all budget tiers, unified-fill idempotency receipts, quarantine resolution, recovery receipts and authorization nonce consumption.

The manifest states the required transaction invariants: one `BEGIN IMMEDIATE` transaction, in-transaction ledger-fingerprint comparison, commit-time revalidation of evidence/snapshot/authorization/stream epoch, same-transaction nonce consumption, unique idempotency keys, all-or-nothing rollback, and a separate independent full-account review before unlock. It is deterministic and non-executable; it has no database connection, SQL write path, nonce store, or unlock API. Attempts to commit are rejected. Production trust, multi-host fencing/HA and independent identity/WORM controls remain hard blockers.

Two tests cover deterministic proposal generation, write-set/invariant completeness, explicit fail-closed blockers, rejection of commit attempts, and rejection of malformed or executable plans. The nonce-consumption entry is bound to the existing `reconciliation_consumed_nonces` table; `recovery_commit_receipts` remains a proposed target table, not an existing production store.

All four workflows passed on this exact source head: push security/acceptance #51359734984, push archive validation #51359735003, PR security/acceptance #51359755936 and PR archive validation #51359756390. Both security/acceptance runs passed **854 backend tests**. Compileall, `pip check`, `pip-audit` (no known vulnerabilities), production wheel build and 69-entry wheel verification passed; archive validation passed.



## 19. Research admission ranking-binding hardening — 2026-12-23

At source head `7f0e0ff18ac7de66b8676a59e86849d523484691`, the research admission ledger now binds the supplied ranking evidence to the exact candidate's PBO and out-of-sample Sharpe, validates the adjusted-p-value and rank fields, and independently reruns candidate-local quality/bias gates before persisting admission. This prevents reusing a ranking for a modified candidate and blocks a forged eligible ranking from bypassing local PIT/survivorship/data-quality gates.

Two regression tests cover stale ranking reuse and forged eligibility for a candidate that fails a local gate. The family-wide multiple-testing correction still depends on a complete, predeclared strategy-family attestation; the admission ledger does not independently authenticate the research data source or certify the statistical experiment family.

Current-head GitHub Actions:
- Push security/acceptance run [#51361555305](https://github.com/Jak810/a-share-quant-system/actions/runs/51361555305): SUCCESS; **856 backend tests passed**.
- Push archive validation run [#51361555485](https://github.com/Jak810/a-share-quant-system/actions/runs/51361555485): SUCCESS; archive checksum/integrity, safe extraction, full backend tests, compileall, production wheel build and test-helper exclusion passed.
- Dependency consistency and pip-audit passed; no known vulnerabilities were reported.
- Production wheel: `qiyun_a_share_quant-1.55.3-py3-none-any.whl`, 69 verified entries.

The release remains a PAPER/reference engineering candidate. The reconciliation importer remains disabled; no quarantined fill is booked, no UNKNOWN reservation is released, and no account is unlocked. Broker sandbox, production identity/KMS/HSM/WORM, multi-host fencing/HA and independent release approval remain outstanding.



## 20. Strict ranking-evidence type enforcement — 2026-12-23

At source head `96a792b168bd383da66f4ca7bdf5110f21f912c6`, research admission now requires literal boolean authority flags (`eligible is True`, `executable is False`), a tuple of well-formed blocker strings, and finite non-boolean numeric ranking metrics. This prevents truthy integers and malformed values from being accepted as ranking authority. Two additional regression tests exercise malformed flag and metric types.

Both push and pull-request security/acceptance runs passed: push #51362171857 and PR #51362178721. The complete backend suite passed **858 tests** in the security/acceptance run. Both push and PR archive validation runs passed: #51362172034 and #51362178729. Compileall, dependency consistency, pip-audit (no known vulnerabilities), production wheel build and 69-entry wheel-content validation passed.

The research ranking family-completeness attestation remains a separate trust boundary; this change validates the shape and candidate-local consistency of the supplied ranking but does not independently authenticate the experiment family or data source. Production and broker blockers remain unchanged.

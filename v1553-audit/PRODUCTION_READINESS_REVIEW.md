

## Recovery manifest immutability and latest verification — 2026-12-23

Source head: `bf980c389ae15d2a6486ee69654eff63a286a7ed`.

The recovery proposal's impact preview is now recursively immutable after digest construction; nested mappings cannot be assigned and nested lists are converted to tuples. Non-string mapping keys are rejected. One regression test covers mutation attempts at multiple nesting levels.

Verification at this exact head:
- Push and PR security/acceptance: SUCCESS; **859 backend tests passed**.
- Push and PR archive validation: SUCCESS.
- Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel verification: PASS; no known dependency vulnerabilities reported.

Scope remains deliberately limited: this proposal is not an executable recovery coordinator. No recovery writes, nonce consumption, quarantine resolution, UNKNOWN reservation release or account unlock are enabled. Broker trust, production identity, KMS/HSM, WORM, multi-host fencing/HA and independent full-account review remain blockers. PAPER-only and live gate closed.


## Signed experiment-family completeness gate — 2026-12-23

Source head: `ef12aeb1187a0bb7901145e3f278ee9c59189525`.

The public strategy-ranking API now rejects the legacy caller-supplied `family_complete=True` assertion. It requires an unexpired signed `ExperimentFamilyAttestation`, an injected verifier and a timezone-aware verification time. The signed proof binds the family ID, inventory digest, experiment count, signer and exact candidate-set digest. That digest covers the complete candidate record, not only p-values, so changing OOS Sharpe or another quality field after signing invalidates the proof.

At this exact head, Push and PR security/acceptance both passed **865 backend tests**; Push and PR archive validation both passed. Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel verification passed.

Residual limitation: cryptographic verification authenticates the signer and signed claim; it does not independently prove that the signer actually enumerated every experiment. A production-grade append-only experiment registry, independently audited inventory generation and signer trust lifecycle remain outstanding. Research admission is not a broker or production execution grant. PAPER/reference only; live trading remains disabled.


## Admission-time family proof revalidation — 2026-12-23

Source head: `4fa37be10d3ae75e9d445005b37924be48d310d8`.

Research admission now requires the signed family attestation and candidate set again. It re-verifies the signature and expiry, confirms that the exact candidate revision is present exactly once, recomputes the full-family ranking using the supplied gates, and rejects any ranking object that does not exactly match the recomputed result. This prevents a forged `RankedCandidate` object from bypassing the signed ranking path at admission.

Push and PR security/acceptance both passed **865 backend tests**; Push and PR archive validation both passed. Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel verification passed.

The independent signer and complete-inventory generation remain trust assumptions requiring a production append-only experiment registry and independent audit. This change does not confer execution rights.


## Signed dataset provenance and registry-backed family attestations — 2026-12-23

Source head: `cbfe59ccba1626411b88170702b73a0f99c4c09f`.

Research ranking and admission now require candidate-specific signed dataset provenance in addition to the existing dataset-quality booleans. The candidate's manifest must bind the exact dataset hash, schema hash, provider, snapshot, retrieval time, availability cutoff and signer key ID; an injected independent verifier and explicit trusted-provider allowlist must accept it at the ranking/admission as-of time. Missing, forged, untrusted, mismatched or future-available manifests block eligibility. The signed candidate-family digest includes the manifest payload and signature, and admission repeats verification.

The append-only SQLite experiment registry can now supply a sealed inventory digest/count to `attest_sealed_experiment_family`, which creates the canonical signed proof via an injected signer. Registry integrity, sealed state and minimum inventory size are checked before proof construction.

Exact-head verification: Push and PR security/acceptance both succeeded with **883 backend tests**; Push and PR archive validation succeeded. Dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed.

Production trust remains incomplete: independent signer/key lifecycle, provider allowlist governance, source-provider truth/completeness, research-runner integration and independent inventory-completeness audit are not established by these modules. The local SQLite registry is a single-host reference and does not establish multi-host HA/fencing. No live broker authorization or execution rights are created. PAPER/reference only; live trading remains disabled.


## Database-level sealed inventory append protection — 2026-12-23

Source head: `40ed7b2b26d58901038c2d07d6ca8687d7faccf6`.

The experiment registry now rejects direct SQL inserts into a sealed family through a database trigger, in addition to API-level checks, update/delete triggers and post-seal digest verification. A regression test proves the direct insert is rejected and the sealed count remains stable.

Push and PR security/acceptance both passed **884 backend tests**; Push and PR archive validation passed. Dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed.

This is local single-host SQLite tamper resistance, not a WORM service or multi-host consensus mechanism. Upstream runner completeness, external signer governance, independent audit, KMS/HSM and HA/fencing remain production blockers.


## 2026-12-24 Recovery transaction boundary clarification

The existing `UnifiedFillCoordinator` posts ordinary verified PAPER fills across the risk-budget, order-lifecycle and accounting books using one SQLite database and transaction. This is a single-host reference path; it is not a distributed/HA coordinator.

The reconciliation importer still has no executable quarantined-fill recovery path. The existing standard-fill transaction does not establish atomic recovery of broker quarantine evidence, recovery-specific dual approval, one-time recovery nonce consumption, quarantine-resolution receipts, full-account snapshot revalidation and separate unlock controls. Consequently, the disabled importer and non-executable recovery proposal remain disabled/non-executable. No quarantined fill may be posted, no recovery nonce consumed, no UNKNOWN reservation released, and no account unlocked.

A future recovery implementation must explicitly extend the single-database transaction boundary and pass crash-injection, concurrent replay, idempotency, stale-fingerprint, nonce-replay and all-or-nothing rollback tests before any production-readiness claim. Production trust roots, HA/fencing and independent full-account review remain separate gates.



## 2026-12-24 Research experiment inventory synchronization adapter

Added `ResearchExperimentRecorder` as an explicit bridge from `AlgorithmResearchRegistry.record_experiment` to the append-only experiment-family inventory. It records successful, failed, abandoned and excluded outcomes. If the second-store mirror fails, the adapter raises `ExperimentInventorySyncError` with the experiment ID; retrying the same ID is idempotent, and family sealing/attestation must wait until the mirror succeeds.

This is deliberately not described as a cross-database atomic transaction. The algorithm registry and family inventory remain separate SQLite stores. Only callers using this adapter are mirrored; upstream runner/search-branch completeness is not established. Production still requires mandatory runner integration, start/termination event capture, independent inventory audit and governed signing keys. The adapter does not grant strategy execution authority.


## Research experiment inventory adapter — verified code head 076c0d6

The explicit adapter mirrors completed algorithm experiments to the sealed-family inventory. Six tests cover normal sync, failed/abandoned outcomes, outage/retry, conflicting retries, invalid metadata and concurrent duplicate submission. On exact source head `076c0d64d792381a1cab3a01ed5bfcb84388e590`, push and PR security/acceptance both passed **890 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed.

The adapter is intentionally not a cross-database atomic commit. It is an explicit integration point, not proof all research execution paths call it. Upstream runner enforcement, start/termination event capture, independent inventory completeness audit, production signer lifecycle and multi-host HA/fencing remain blockers. Research admission still does not authorize execution.


## Experiment inventory parity gate — verified source head a19c58f

The experiment adapter now binds artifact hashes to the registered strategy code hash and records candidate ID/outcome in canonical evidence. A read-only parity check compares algorithm-registry experiments with family-inventory rows and rejects missing/malformed mirrors. It does not seal or attest: the two SQLite stores are read independently, and this check does not prove upstream runner completeness or provide a cross-database freeze.

Eight focused tests cover retry, concurrency, missing mirror, conflicting replay and evidence binding. On exact source head `a19c58f021265beddac1fe40d84257a13d9ddb4a`, push and PR security/acceptance both passed **892 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed. No known dependency vulnerabilities were reported.

Mandatory runner integration, independent completeness audit, governed signing keys and multi-host HA/fencing remain production blockers. Research admission still does not authorize strategy execution.


## Research runner wrapper — verified source head ebdaf67

Added an opt-in `run_experiment` wrapper that records a successful result before returning, records a failed outcome before re-raising an experiment exception, and rejects non-mapping results after recording failure. It stores exception type and a digest rather than raw exception text. This does not prove all existing runner/search paths use the wrapper, and abrupt process termination before completion is not yet captured as ABANDONED.

Exact-head verification: push and PR security/acceptance both passed **895 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed. No known dependency vulnerabilities were reported. Mandatory runner migration, durable start-event capture, independent inventory audit, signer governance and HA/fencing remain production blockers.

## Durable opt-in research-runner start capture — 2026-12-24

The opt-in `ResearchExperimentRecorder.run_experiment` path now persists a `STARTED` event before invoking the research callable. Duplicate starts cannot silently execute the same experiment twice. A recovery method requires an injected process/lease authority to return the literal boolean `False` before it records an `ABANDONED` trial; age/timeout alone is not proof of process death. If the algorithm result was already committed but its family-inventory mirror failed, recovery reconstructs the mirror from the immutable algorithm record and does not rerun the experiment.

Exact source head `fc3a349e9859587de3977929d1adaa361c1d941e`: push security/acceptance passed **900 backend tests**, and push archive validation passed. Compilation, dependency consistency, pip-audit and production wheel checks passed.

This is not yet mandatory integration. `ResearchExperimentQueue`, existing backtest/search runners and all upstream trial paths have not been migrated. The process-state authority is caller-supplied, and the two SQLite registries are still separate stores. Cross-database atomicity, independently audited upstream completeness, signer governance and multi-host HA/fencing remain open production blockers. No strategy execution rights are created.

## Research queue lease-attempt audit evidence — 2026-12-24

The durable `ResearchExperimentQueue` now stores a SHA-256 digest of each attempt's lease token and its lease deadline in `CLAIMED` events. A reclaim event records the previous worker ID, previous lease deadline, prior lease-token digest, a `previous_attempt_fenced` flag and the new attempt digest/deadline. Raw lease tokens are not exposed in the event log. The lease token fence prevents a stale attempt from committing a result after another worker has reclaimed the job; it does not prove the old process physically stopped.

Exact source head `8c82f0127b1e5bba72248c18d56d68db1e214920`: push security/acceptance passed **900 backend tests**, and push archive validation passed. PR workflows are being verified separately.

The queue is still not automatically synchronized with the separate algorithm/family-inventory registries. Universal runner migration, inventory completeness audit, external signer governance, cross-database atomicity and multi-host HA/fencing remain blockers. No strategy execution rights are created.

## Opt-in global research queue to experiment inventory integration — 2026-12-24

`ResearchExperimentQueue.run_one` now accepts an optional `ResearchExperimentRecorder`. When configured, it records the validated runner outcome in the algorithm registry and family inventory. Each queue lease attempt receives a distinct experiment ID, bound to the queue job ID, worker ID, lease-token digest and lease deadline in the durable start journal. This ensures reclaimed attempts are counted independently for family-wide multiple-testing controls rather than overwritten. Runner provenance and metric validation run inside the recorder wrapper, so failed attempts are also inventoried. The public `get_start_event` accessor exposes persisted start context for an external process/lease liveness authority.

Exact source head `cbb8e518b10e5b9654dde0d0d0bfbf7be1eea4c0`: push and PR security/acceptance both passed **902 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit, compileall and production wheel checks passed.

Remaining limitations: the integration is opt-in, not universal; all other runners/search paths have not been migrated. Lease expiry is a fencing boundary, not proof of process death. External process-liveness authority is still required for ABANDONED recovery. The two registries are separate SQLite databases, so no cross-database atomicity is claimed. Independent upstream inventory completeness, signer/key governance and multi-host HA/fencing remain blockers. No strategy execution rights are created.

## Signed dataset provenance in recorded research queue runs — 2026-12-24

The global research queue now persists an optional signed provider manifest on `DatasetManifest`. The manifest binds provider/dataset/snapshot IDs, dataset and schema hashes, retrieval/availability timestamps, signer key ID and signature. An explicitly configured verifier and trusted-provider allowlist are required whenever a manifest is supplied. For queue runs using `ResearchExperimentRecorder`, a signed manifest is mandatory and is verified both at enqueue and again immediately before runner execution. Dataset ID, content digest and point-in-time cutoff must match. The manifest and its digest are retained in immutable job evidence, enqueue events and experiment start/result evidence.

Research job identity and dataset/config/seed metadata are protected from direct SQL mutation; job rows cannot be deleted. Old jobs without provenance preserve their canonical serialization and idempotent enqueue behavior, but cannot enter the recorded family-inventory path.

Exact source head `fbbe9a899779f4550a236b76c213a6c1e5591d0e`: **907 backend tests passed**; push and PR archive validation passed; compileall, dependency consistency, pip-audit and production wheel checks passed.

The verifier and provider allowlist remain externally governed trust inputs. Signature validity does not independently prove source completeness or truth. The recorder integration remains opt-in, and other runner/search paths remain unmigrated. Cross-database atomicity, independent upstream completeness audit, signer governance and multi-host HA/fencing remain production blockers.

## Sealed experiment-family start guard — 2026-12-24

The append-only family registry now exposes an integrity-checked `is_sealed` check. The recorder checks it before persisting a new start event or invoking user experiment code, and rejects new starts for sealed families. A regression test proves no runner call or STARTED row is created after sealing.

Exact source head `4d9e248375d9f9ee8e654741f52c7a96211f741e`: PR security/acceptance passed **908 backend tests**; PR archive validation and push archive validation passed. Push security/acceptance is completing.

The guard was superseded by the same-database active-run/seal transaction described in the later readiness section. Cross-database atomicity and universal runner migration remain production blockers.

## Atomic experiment active-run/seal coordination — 2026-12-24

The family inventory database now has active-run slots and append-only STARTED/COMPLETED/CANCELLED_BEFORE_START lifecycle events. `begin_run` and `seal` serialize through the same SQLite write transaction, so a recorder-integrated run either acquires a slot before sealing or is rejected after sealing. `complete_run` writes the inventory row and closes the slot atomically. Direct deletion, identity mutation, reactivation and unaudited closure of active-run history are blocked.

The recorder acquires the inventory slot before writing its separate algorithm-registry start journal. Orphan slots with no algorithm STARTED event can only be released after age gating and an external liveness authority returns literal `False`. Started runs use the existing ABANDONED/mirror-recovery path. Exact duplicate inventory replay after seal permits a final start-journal status reconciliation without changing sealed evidence.

Exact source head `f9f08b95e18300a4a2975ee76f661a81dd9e55f2`: PR security/acceptance passed **915 backend tests**; PR archive validation passed; push archive validation passed. Push security/acceptance is completing.

This prevents the local family-seal race for recorder-integrated trials but does not provide cross-database atomicity between algorithm and inventory registries. External liveness authority, universal runner migration, independent completeness audit, signer/key governance and multi-host HA/fencing remain blockers.

## Active-run schema migration verification — 2026-12-24

A regression test now opens a database containing the pre-`active`-column active-run table, verifies automatic schema migration, then successfully starts/completes a run and reads its append-only lifecycle events.

Exact source head `a332e7acc3dab33f86cd438d682a979f9787e050`: push and PR security/acceptance both passed **916 backend tests**; push and PR archive validation both passed. Compileall, dependency consistency, pip-audit and production wheel checks passed.

The earlier preflight-only sealed-family guard is superseded by the same-database active-run/seal transaction for recorder-integrated trials. Cross-database atomicity and migration of every upstream runner remain unresolved.

## Durable start-to-result evidence binding — 2026-12-24

Before writing an experiment result, `record_completed` now loads its durable start event and checks the exact candidate/family, dataset hash and cutoff, config hash, code artifact hash, actor and start timestamp. It embeds the immutable start execution context into the recorded result evidence. The queue supplies the complete signed provider-manifest fields and per-lease identity in that context, including for FAILED and ABANDONED outcomes. Callers cannot replace the persisted context with a different mapping.

Exact source head `39ccfe01c204f9747a08440c6567e86544a20be5`: push and PR security/acceptance both passed **917 backend tests**; push and PR archive validation both passed. Compileall, dependency consistency, pip-audit and production wheel checks passed.

Historical/manual direct completion records without a STARTED event remain supported for compatibility, but do not gain active-run protection. Production execution must use the durable start protocol. Algorithm and inventory registries remain separate SQLite stores; cross-database atomicity, universal runner migration and independent upstream completeness are still open.

## Explicit legacy completion opt-in — 2026-12-24

A completed result without a durable STARTED event is now rejected by default. Only historical/manual imported records may opt in with `allow_unstarted_legacy=True`; this path intentionally has no active-run lease and must not be used for live execution.

Exact source head `495b3be63afc51a2986cf7d910aa34b8671c7224`: PR security/acceptance passed **918 backend tests** and PR archive validation passed. Push archive validation passed; push security/acceptance is completing.



## Durable crash recovery and backtest entrypoint — 2026-12-24

The research recorder now commits a durable `STARTED` journal entry before executing user experiment code. The journal binds the candidate/family, dataset hash and cutoff, configuration and code-artifact hashes, actor, start timestamp and bounded execution context. An age threshold is only a scan filter: recovery requires an external process/lease authority to return literal `False` before recording an `ABANDONED` trial. If an algorithm result exists but its separate inventory mirror was interrupted, recovery retries the mirror from that immutable result and does not rerun the experiment body. Orphan inventory leases created before the durable journal is written have a separate conservative cleanup path.

A new `run_backtest` entrypoint executes the repository's research-only backtester inside the durable wrapper and records bounded summary metrics. It rejects malformed/non-finite report values and converts an infinite profit factor (no gross loss) into JSON-safe null plus an explicit `NO_GROSS_LOSS` status.

Exact source head `310ff366a52288272d25645f67ca1d990bf5a977`: push and PR security/acceptance passed **919 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed.

Remaining limits: this is an opt-in integration seam, not proof every existing research/search runner uses it. The liveness callback is an external trust boundary. Algorithm and inventory registries remain separate SQLite stores; cross-database atomicity, independent proof of upstream trial completeness, production signer/key governance and multi-host HA/fencing remain open. No live-trading authority is granted.


## Research queue default recorder enforcement — 2026-12-24

The global research queue now fails closed by default: `run_one` requires a concrete `ResearchExperimentRecorder` before claiming a job. Missing or fake structural recorders are rejected before execution, and the job remains QUEUED. The legacy unrecorded mode requires the explicit `require_experiment_recorder=False` constructor option and is intended only for compatibility/testing, not family-wide multiple-testing research.

Exact source head `5e36742086f5ded2f24a4cbb09d79165d64daf1c`: push and PR security/acceptance passed **921 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit, compileall, production wheel build and 72-entry wheel-content verification passed.

This enforcement covers the built-in queue entrypoint. It does not prove all custom runner/search paths in the repository or future integrations use the recorder. External process liveness, independently audited trial completeness, signer/key governance and cross-database atomicity remain production blockers.


## Queue lease-reclaim audit correlation — 2026-12-24

The queue's append-only `LEASE_RECLAIMED` event now carries the deterministic prior research experiment ID derived from the previous lease token, alongside the previous lease-token digest and fencing evidence. It stores no raw lease token. An external liveness/recovery authority can use this ID to locate the matching durable STARTED event and decide whether the old attempt is still running or may be recorded as ABANDONED.

Exact source head `e15b42fb859857c0835224ec49142959686e1644`: push and PR security/acceptance passed **921 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed.

The event correlation is not a process-liveness oracle and does not automatically recover an attempt. External liveness confirmation and operator/governance controls remain necessary.


## Queue terminal-event timestamp correction — 2026-12-24

Queue terminal events and the job's `updated_at` now use a validated completion timestamp obtained after the injected runner returns, rather than the original claim timestamp. The clock is injectable for deterministic tests and must produce an aware timestamp. This preserves accurate audit chronology for long-running jobs.

Exact source head `b119a90f3153114eb7c57d5b672a2f5fc1984ac8`: push and PR security/acceptance passed **922 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit, compileall, production wheel build and wheel-content verification passed.

This change updates queue terminal-event chronology only; it does not alter experiment recorder start/end clock semantics or lease ownership.


## Durable journal and family attestation parity enforcement — 2026-12-24

The experiment STARTED journal is now guarded by SQLite triggers: immutable identity/payload, no deletion, insert-only STARTED state and a one-way STARTED→COMPLETED transition. Family parity requires a matching completed start record bound to the algorithm experiment's candidate/family/experiment/dataset/config/artifact/actor/context and completion timestamp, unless the row is explicitly marked as a legacy import through the controlled legacy path. Direct unstarted algorithm rows, incomplete journals and mismatched records block parity.

The family-attestation helper now requires the concrete `ResearchExperimentRecorder` attached to the same inventory registry, verifies algorithm/inventory parity, and checks that the parity count exactly matches the sealed inventory count before signing.

Exact source head `255d75dff1830796b26a5b4bff2686da232c64d5`: push and PR security/acceptance passed **926 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit, compileall, production wheel build and 72-entry wheel-content verification passed.

Residual boundary: parity is a point-in-time comparison across two independent SQLite stores, not an atomic cross-database freeze. Upstream runners must be quiesced and an independent inventory barrier obtained before sealing/signing. The signer’s signature does not independently prove upstream experiment completeness.


## Market-data contract and daily-update recovery — 2026-12-24

Market ingestion now enforces canonical OHLCV/request/batch contracts, rejects boolean numeric values, validates market flags, normalizes batch ordering, and rejects duplicate keys. Provider sync rejects partial requested-code coverage before writes. SQLite market flags are checked for corruption on read; trading calendar writes and queries validate source identifiers, date rows and SHA-256.

Failover is limited to classified transport failures and empty responses. Contract/data-quality errors propagate rather than being hidden by another vendor. AkShare request errors are wrapped in a redacted transport exception; unexpected provider exception messages are not stored in daily-update history.

Daily-update idempotency is now scoped to the full request identity (security universe, range, adjustment basis, expected calendar, provider priority, target store and run label). The provider batch digest is retained in the run report. Stale runs can be marked failed only after an external liveness authority returns literal `False`; late completion is fenced from overwriting the recovered state.

Exact source head `69b0c37bfa4122084d7d8a43034d7e01b3d168d0`: push and PR security/acceptance passed **946 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit, compileall, production wheel build and 72-entry wheel verification passed.

Production boundary: provider tests are controlled/mocked; no live AkShare connectivity, authenticated snapshot completeness, independently verified exchange calendar, data SLA or broker sandbox validation is claimed. Real production provider and calendar integration remain open.


## Signed daily-update provenance bridge — 2026-12-24

A versioned canonical OHLCV schema descriptor/SHA-256 now participates in daily-update idempotency and provenance manifests. Daily-update reports persist the provider batch digest, latest returned bar timestamp (`available_through`) and actual retrieval/completion time.

The new `sign_daily_update_snapshot` helper creates a `SignedDatasetManifest` only from a successful, coverage-complete report that exactly matches the durable `UpdateRunStore` record. It binds provider ID, run/snapshot ID, batch digest, schema digest, availability/retrieval times and the externally governed signer key ID. Caller-forged or modified reports are rejected; future availability timestamps fail manifest validation.

Exact source head `3c53829e9260fce9e7b1611d7778633b3acd50be`: push and PR security/acceptance passed **949 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit, compileall, production wheel build and 72-entry wheel verification passed.

The signed statement is only as trustworthy as its recorded ingestion evidence, signer/verifier and provider allowlist. It does not independently prove provider truth, upstream completeness, exchange-calendar correctness or key governance.



## Research queue and persisted provenance hardening — 2026-12-24

At exact source head `47303db34e0aebaa2bf1ad166d5a3ce8cfca48de`, the global research queue requires a durable experiment recorder by default and refuses to claim/execute a job when it is absent. Daily-update signing verifies the exact report against its persistent run record and requires complete coverage plus dataset batch hash and timestamps. The research backtest entrypoint now rejects semantically invalid metrics and records such failures as `FAILED` trials.

Push and PR security/acceptance both passed **950 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

Remaining production gaps are unchanged: this is not proof every upstream runner uses the recorder; independent upstream experiment-family completeness and provider/key governance are outstanding; cross-database atomic recovery, production multi-host HA/fencing, authenticated production market-data provider/calendar and broker sandbox/deployment remain unverified. PR remains Draft/Open/unmerged; no live-trading authority is enabled.



## Signed runner quiescence barrier — 2026-12-24

At exact source head `b151273e80633038cd690e71ff0ad3929fc3297a`, sealed-family attestation creation now requires an independently signed runner-controller barrier bound to the exact sealed experiment inventory digest/count and registered runner inventory digest. The proof requires zero active runs, a valid independent signature, and a maximum 15-minute lifetime. Its digest is included in the family attestation's signed canonical payload.

Push and PR security/acceptance passed **952 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

Residual boundary: the runner barrier is only as complete as the externally governed runner inventory and controller. It cannot prove that every custom/external search path is registered or that all trials were reported. Independent upstream completeness audit, production signer/controller governance, cross-database atomic recovery, HA/fencing, authenticated production market-data/calendar and broker sandbox remain open. PR remains Draft/Open/unmerged; no live-trading authority is enabled.

## Research queue lease-reclaim gate — 2026-12-24

The queue no longer reclaims an expired RUNNING lease solely because its deadline elapsed. Reclaim requires an injected independent worker-state verifier for the exact prior worker ID and lease token, and only the literal boolean `False` permits takeover. Missing verifier, uncertain return values, or verifier exceptions fail closed. The event name `previous_attempt_commit_fenced` explicitly describes queue-commit fencing and does not claim the old process was terminated.

Exact source head `10a89dd0dc7b2bd42ecd92c0931457768ce7631f`: push and PR security/acceptance passed **954 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit, compileall, production wheel build and 72-entry wheel verification passed.

This is still dependent on a deployment-supplied trusted liveness authority. The repository does not implement cross-host process termination, durable distributed fencing or HA. Exactly-once execution and production-grade multi-host recovery are not claimed. PR remains Draft/Open/unmerged; live trading and reconciliation importer remain disabled.


## 2026-12-24 — Final queue test correction and exact-head revalidation

Latest tested branch head: `10a89dd0dc7b2bd42ecd92c0931457768ce7631f`.

- Corrected two legacy queue tests to configure explicit untracked compatibility mode on the queue instance, rather than passing a constructor option to `run_one`. Runtime default remains recorder-required and fail-closed.
- Exact-head push and PR security/acceptance both passed **954 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.
- Runner quiescence proof and family attestation changes remain included: independent signed zero-active-run barrier, exact sealed inventory binding, 15-minute maximum validity, and barrier digest bound into the family signature.

This is a test-fixture correction plus exact-head revalidation; it does not relax the queue's default recorder requirement or any production safety boundary.

## Unified ledger database identity hardening — 2026-12-24

`UnifiedFillCoordinator` now rejects SQLite per-connection in-memory databases and resolves the persistent file path before creating its budget, order and accounting ledger adapters. This prevents a configuration that would violate the required shared-file transaction boundary. Tests assert rejection of `:memory:` and exact canonical path identity across all child ledgers. Source commit: `3ba8d98d8e5efd056c6e59d4cf0f37ecb6ca6233`; tests: `3eef74acf16ff9982305a0274ed2ed8d114ed463`.

Exact tested head `679a4b937579a324642436c989d28d5fb60a61d2`: push and PR security/acceptance passed **956 backend tests**; push and PR archive validation passed.

This does not enable reconciliation-only missing-fill recovery. The importer remains disabled; no recovery receipt or nonce is consumed; quarantine is not resolved and reconciliation locks are not released. Multi-host transaction coordination, HA/fencing, production broker trust roots and independent full-account review remain unresolved.


## 2026-12-24 — Unified ledger database identity hardening

Exact tested source head: `74ff1ba40477e83f2b14bc7ec143b85483f952f9`.

- `UnifiedFillCoordinator` now accepts only `str`/`Path` persistent database paths, rejects `:memory:` and SQLite URI aliases (including shared-cache memory URIs), rejects malformed path strings, and canonicalizes the path to one resolved absolute filesystem location.
- The same canonical database path is passed to the risk-budget, order-lifecycle and accounting ledgers, preventing accidental per-connection in-memory databases from splitting what is intended to be a single SQLite transaction.
- Tests cover memory/URI rejection, invalid path input types and canonical shared-path identity across all sub-ledgers.
- Exact-head push and PR security/acceptance passed **957 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

This hardens the single-file atomic PAPER posting foundation. It does not implement or enable the quarantined-fill recovery importer; the recovery commit protocol remains non-executable, and no nonce is consumed, no reservation is released and no account is unlocked.

## Per-fill realized-PnL receipt binding — 2026-12-24

The internal PAPER ledger audit now compares each accounting fill's `realized_pnl` directly with the same field in the immutable unified-fill receipt. This catches coordinated tampering of both the per-fill accounting detail and account aggregate, which a sum-only check would not detect. A regression test changes both values and confirms the immutable receipt causes a MISMATCH and account lock.

Exact source head `151f14d22b2b5ea2038da22a7d4a9c478553df11`: push and PR security/acceptance passed **980 backend tests**; push and PR archive validation passed; dependency consistency, pip-audit (no known vulnerabilities), Python compilation, production wheel build and 72-entry wheel verification passed.

This is an internal cross-ledger invariant, not independent broker reconciliation or production certification. The recovery importer remains disabled; no quarantined fill is booked, no recovery nonce is consumed, no UNKNOWN reservation is released and no account is unlocked. PR #2 remains Draft/Open/unmerged.

## Cash and net-position reconstruction from immutable receipts — 2026-12-24

The internal PAPER audit now rebuilds cash from account initial cash plus every immutable unified-fill receipt, using the associated lifecycle order side and the receipt's quantity, price and fees. It also rebuilds net instrument quantities and compares them with the aggregate FIFO lot book. A mismatch locks the account. Regression tests cover cash tampering and FIFO lot quantity tampering; the full-sell lifecycle test now creates its opening inventory through a real unified buy fill and sells it on the next day.

Exact tested head `1864dc1c91f79517a4aa396ece165683911200df`: push and PR security/acceptance passed **982 backend tests**; push and PR archive validation passed; dependency audit found no known vulnerabilities, Python compilation passed, production wheel built and all 72 wheel entries verified.

This remains an internal PAPER consistency check, not independent broker cash/position reconciliation. Corporate actions, external cash movements and production opening-position imports need separately governed source events. Live trading and reconciliation recovery importer remain disabled.

## Receipt-bound cash, position and FIFO cost audit — 2026-12-24

The internal PAPER audit now binds opening cash to the immutable account-open event, rebuilds cash and net instrument quantities from immutable unified-fill receipts, and compares them with account cash and aggregate FIFO lots. Every remaining FIFO lot must map to a valid immutable BUY receipt; lot ID, instrument, trade date, unit cost and quantity ceiling are checked against that receipt. Mismatches lock the account.

Regression coverage includes account cash, opening cash, FIFO quantity and unit-cost tampering. The full-sell test now establishes inventory through a real unified BUY fill and sells it on the next trading day.

Exact tested head `59b3c3e4fff026f5d859e5430130619b3ce53ad2`: push and PR security/acceptance passed **984 backend tests**; push and PR archive validation passed; pip-audit found no known vulnerabilities, compile passed, production wheel built and all 72 entries verified.

This is internal single-database PAPER consistency, not independent broker reconciliation. Corporate actions, external cash movements and governed production opening-position imports remain open. Live trading and reconciliation recovery importer remain disabled.

## Append-only accounting event cross-check — 2026-12-24

The internal audit now requires exactly one `UNIFIED_FILL_POSTED` append-only accounting event for each immutable unified-fill receipt. It cross-checks event identity and the receipt's common execution, monetary and risk fields; missing, duplicate, malformed or mismatched events lock the account. A regression test covers duplicate insertion of a posting event.

Exact tested head `b5ed7333ac2d7867d93a690b9e37b658a5310e61`: push and PR security/acceptance passed **985 backend tests**; push and PR archive validation passed; pip-audit found no known vulnerabilities, compile passed, production wheel built and all 72 entries verified.

This is a single-database PAPER consistency check, not broker-independent reconciliation, WORM or production-grade tamper-proof storage. Live trading and the reconciliation recovery importer remain disabled.

## Sequential immutable cash-event chain audit — 2026-12-24

The internal PAPER audit now replays UNIFIED_FILL_POSTED events in event-ID order. The first cash_before must equal immutable opening cash; each BUY/SELL cash transition must match quantity, price and fees; and each subsequent cash_before must equal the prior event's cash_after. A regression test bypasses the append-only trigger in a test database, tampers with the event's opening cash, and confirms the audit locks the account.

Exact source head 4d1dafc9c9c5de1a785b2e11db8cc961983b37b0: push and PR security/acceptance passed 986 backend tests; push and PR archive validation passed; dependency audit found no known vulnerabilities, Python compilation passed, production wheel built and all 72 entries verified.

This remains an internal single-database PAPER consistency check, not independent broker reconciliation, WORM or production certification. Live trading and the reconciliation recovery importer remain disabled.

## Append-only strategy adaptation evidence and strict input boundaries — 2026-12-24

StrategyEvidenceStore now blocks UPDATE and DELETE on historical strategy observations. TradeObservation rejects booleans masquerading as numeric PnL, invalid datetime objects and invalid partition types. Regime-weight proposal inputs now strictly validate finite numeric weights/steps, positive integer sample thresholds, store type and non-empty identifiers.

Exact source head f440234fbaaeab70c18f33da9ec3d7a5fe693ba7 passed push/PR security and acceptance with **989 backend tests**, both archive validation workflows, dependency audit (no known vulnerabilities), Python compilation, production wheel build and 72-entry verification.

SQLite triggers are application-level append-only controls, not external WORM or protection against privileged database administrators. Adaptation remains research-only; it does not alter live strategy weights or grant trading permissions.


## PAPER cash/corporate-action calculation precision — 2026-12-24

Source head `776c84af30f0318b2d42ea2210bb1ec9f716378c` adds bounded high-precision Decimal arithmetic to the pure cash-movement, dividend and split-calculation layer. Monetary multiplication/addition now runs under an explicit 512-digit context after validating decimal significant digits and exponent bounds; integer quantities and ratios are bounded, and lot/instrument identifiers must be canonical. Four regression tests cover large exact cash, dividend and cost-basis arithmetic plus invalid exponent/quantity/identity inputs.

Exact-head verification: push and PR security/acceptance passed **1,006 backend tests**; push and PR archive validation passed; dependency consistency passed; pip-audit reported no known vulnerabilities; Python compilation and production wheel build passed; all **73 wheel entries** were verified.

This remains a pure calculation layer. It does not post deposits, withdrawals, dividends or splits, and it does not provide a governed event writer, dual-person identity authentication, external source verification or cash/position replay. Repeating split unit costs are represented at 50 significant digits while the total lot cost basis remains the exact authoritative amount. Live trading and the reconciliation recovery importer remain disabled; PR #2 remains Draft/Open/unmerged.


## Immutable accounting-event contract and dual-approval validation — 2026-12-24

Source commits: `a4cf553eed7d2726b36180707b92b784fcc0d34d` and strict event-type validation fix `82c0d1fbe27bb64d997b7951cdf25de37fa8406c`.

A new pure contract module defines immutable event envelopes binding local event/account identity, event type, source namespace/event ID, currency, effective/creation times, raw source payload digest, signed-source metadata, cash/quantity deltas and recursively frozen canonical terms. The idempotency identity is derived from source namespace plus source event ID; different content under the same source identity yields a different canonical digest. Injected source verification requires an explicit trusted-key allowlist and literal `True` from the verifier.

Dual-approval validation requires exactly two distinct approvers, neither equal to the initiator; both approvals bind the same request digest, have valid time windows, distinct nonces and signatures accepted by an injected verifier returning literal `True`. Ten regression tests cover identity/content binding, immutability, event semantics, strict input boundaries, source signature checks and dual-approval checks.

Exact-head verification on `82c0d1fbe27bb64d997b7951cdf25de37fa8406c`: push/PR security and acceptance plus push/PR archive validation all succeeded; **1,016 backend tests passed**; dependency consistency, compile and production wheel build passed; pip-audit reported no known vulnerabilities; all **74 wheel entries** were verified.

This is a contract/validation layer only. No production identity provider, durable nonce replay store, trusted source-key lifecycle, database event writer, atomic cash/position posting, source-sequence continuity service or accounting replay has been implemented. No approval or source verification result grants posting authority. Live trading and the reconciliation recovery importer remain disabled; PR #2 remains Draft/Open/unmerged.


## Accounting event semantic constraints — 2026-12-24

The pure event contract now binds cash-movement terms to the exact cash delta: deposits require decimal-string principal/fee and `cash_delta = principal - fee`; withdrawals require `cash_delta = -(principal + fee)`. Cash movement envelopes cannot also mutate instruments or share quantities. Dividend envelopes bind eligible quantity, gross per-share amount, gross total, withholding, net total and cash delta; gross and net arithmetic must reconcile exactly, while zero-net outcomes are allowed. Split/reverse-split/bonus envelopes require an instrument and positive integer ratio, and cannot carry cash or uncomputed quantity deltas. Rights, merger and delisting event types are explicitly rejected until their semantics are designed.

Exact source head `56926b37233021cdbfb75d4fad8b3d64642e8db5`: all four push/PR security and archive workflows passed; **1,020 backend tests passed**; dependency consistency, compile and production wheel build passed; pip-audit reported no known vulnerabilities; all 74 wheel entries verified.

These are validations of proposed event data only. They do not check available/reserved cash, post entries, enforce durable nonce consumption, authenticate human approvers or providers, or replay cash and FIFO positions. No posting authority is enabled.


## 2026-12-24 — PAPER cash-event writer implemented

The unified coordinator now supports atomic PAPER posting for deposits, withdrawals and cash dividends. One SQLite `BEGIN IMMEDIATE` transaction writes the append-only accounting event, updates cash, stores an idempotency receipt and signed source evidence, and consumes two distinct approval nonces. It rejects source-identity conflicts, stale source sequences, invalid/expired approvals, future-dated events, locked accounts and cash overdrafts. Dividend quantity is checked against the current PAPER lots.

The internal audit now replays fills and cash events in event order and verifies the account cash total, event receipt binding, original source payload digest and dual-approval nonce journal. The source evidence, event receipts and approval nonce rows have immutable triggers.

Exact tested source head `3b50f1b369ec1e866ecef97e5525ded24304b2dd`: 1,029 backend tests passed; all push security/acceptance and archive workflows succeeded; dependency consistency, pip-audit, compilation, wheel build and 74 wheel entries verified.

**Not production ready:** this is a single-host PAPER SQLite implementation. The source/approval verifiers are injected interfaces; no production identity provider, KMS/HSM, provider onboarding, independent entitlement source, WORM or HA/fencing is certified. Share corporate actions remain blocked because FIFO lot transformation/replay is not implemented. Broker sandbox and domestic market-data integration still require external accounts/credentials and separate production isolation.

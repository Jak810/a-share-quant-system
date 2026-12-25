

## 21. Recovery manifest recursive immutability — 2026-12-23

At source head `bf980c389ae15d2a6486ee69654eff63a286a7ed`, the non-executable recovery commit proposal now recursively freezes its ledger-impact preview: nested mappings are exposed as read-only mappings and nested lists as tuples. Preview mapping keys must be strings before canonicalization. A regression test verifies that neither top-level nor nested mutation can alter the proposal after its digest is derived.

All four GitHub Actions workflows passed on this exact head:
- Push security/acceptance #51364499730: SUCCESS; **859 backend tests passed**.
- Pull-request security/acceptance #51364512004: SUCCESS; the same complete suite passed **859 tests**.
- Push archive validation #51364499771: SUCCESS.
- Pull-request archive validation #51364512000: SUCCESS.
- Python compileall, dependency consistency, pip-audit (no known vulnerabilities), production wheel build and 69-entry wheel validation passed.

This is an integrity improvement to the review manifest only. It does not implement a database-backed recovery coordinator, recovery receipt store, atomic nonce consumption, quarantine posting, reservation release or account unlock. The importer remains disabled and the release remains PAPER/reference only.


## 22. Signed experiment-family completeness gate — 2026-12-23

Source head: `ef12aeb1187a0bb7901145e3f278ee9c59189525`.

Strategy ranking no longer accepts the caller-controlled `family_complete=True` flag as evidence. The public `rank_candidates` entry point now requires an unexpired `ExperimentFamilyAttestation`, an injected independent signature verifier, and an aware verification timestamp. The signed proof binds a predeclared family identifier, immutable inventory SHA-256, experiment count, signer identity and the candidate-set digest. The candidate-set digest now covers the complete serialized candidate record, including artifact/evidence hashes, p-value, ranking metrics, bias gates and dataset-quality evidence; changing a non-p-value metric after signing invalidates the proof.

Verification on this exact source head:
- Push security/acceptance #51369054975: SUCCESS; **865 backend tests passed**.
- Pull-request security/acceptance #51369062392: SUCCESS; **865 backend tests passed**.
- Push archive validation #51369054998: SUCCESS.
- Pull-request archive validation #51369062447: SUCCESS.
- Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel validation passed.

Important limitation: the attestation is only as trustworthy as the independently configured signer/verifier and the process that constructs the signed inventory. No production experiment registry or independently audited global inventory source is claimed. Research ranking/admission remains research-only and does not grant execution authority. All trading/production boundaries remain unchanged.


## 23. Admission-time family proof and ranking revalidation — 2026-12-23

Source head: `4fa37be10d3ae75e9d445005b37924be48d310d8`.

The two-person research-admission ledger now independently re-verifies the signed experiment-family attestation at admission time, requires the exact candidate revision to appear exactly once in the attested family, recomputes the complete family ranking using the supplied gates, and rejects any caller-provided `RankedCandidate` that differs from the recomputed result. This closes the prior gap where a caller could construct a plausible ranking dataclass and submit it without presenting the signed family proof again.

At this exact head, Push and PR security/acceptance both passed **865 backend tests**; Push and PR archive validation both passed. Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel validation passed.

The signer/inventory limitations described in section 22 remain: the signed assertion still depends on a trusted independent signer and a genuinely complete inventory-generation process. No production experiment registry or independently audited global inventory is claimed.


## 24. Signed dataset provenance enforced by research ranking and admission — 2026-12-23

Source head: `cbfe59ccba1626411b88170702b73a0f99c4c09f`.

Research candidates now carry a `SignedDatasetManifest` binding provider, dataset, snapshot, data SHA-256, schema SHA-256, retrieval/availability timestamps and signer key ID. The public ranking path verifies the manifest signature through an injected verifier, checks the provider against an explicit allowlist, requires the manifest data hash to match the candidate's dataset-quality evidence, and rejects data that was not available as of the ranking timestamp. Missing, untrusted, mismatched, forged or future-dated provenance adds `DATASET_PROVENANCE_UNVERIFIED`; such candidates cannot rank as eligible. Research admission repeats the same verification while recomputing the family ranking. Candidate-family signing now binds the exact signed manifest payload and signature, and provenance verification is bound to the individual candidate revision to prevent proof reuse across candidates sharing a data hash.

The append-only experiment registry is now connected to attestation construction. `attest_sealed_experiment_family` obtains the sealed inventory digest and count from the registry and asks an injected signer to sign the canonical family proof. It refuses an unsealed family and rejects an inventory count smaller than the candidate set. Tests cover successful signing/verification, unsealed and undersized inventories, untrusted providers, missing manifests, forged signatures and candidate-specific proof reuse.

Verification on this exact source head:
- Push security/acceptance #51377478805: SUCCESS — **883 backend tests passed**.
- Pull-request security/acceptance #51377489660: SUCCESS — **883 backend tests passed**.
- Push archive validation #51377478753: SUCCESS.
- Pull-request archive validation #51377489598: SUCCESS.
- Dependency consistency, pip-audit (no known vulnerabilities), Python compileall, production wheel build and wheel-content verification passed.

Residual limitations: signature verification depends on the configured independent verifier, trusted key lifecycle and provider allowlist. The registry proves integrity of submitted rows and sealed inventory, but does not independently prove that an upstream research runner submitted every experiment. Runner integration, external signer governance and independent completeness audit remain outstanding. The dataset manifest does not certify the upstream provider's truthfulness or completeness. Research admission remains non-executable and grants no broker or live-trading authority.


## 25. Sealed experiment inventory blocks out-of-band inserts — 2026-12-23

Source head: `40ed7b2b26d58901038c2d07d6ca8687d7faccf6`.

The SQLite experiment registry now has a database-level `BEFORE INSERT` trigger that rejects direct inventory inserts after a family is sealed. This closes the gap where API-level checks prevented appends but a direct SQL writer could still append a row; update/delete protection and digest verification remain in place. A regression test attempts a direct SQL insert into a sealed family and confirms it is rejected while the sealed inventory count remains unchanged.

Exact-head verification:
- Push security/acceptance #51377838209: SUCCESS — **884 backend tests passed**.
- PR security/acceptance #51377852777: SUCCESS — **884 backend tests passed**.
- Push archive validation #51377838003: SUCCESS.
- PR archive validation #51377852509: SUCCESS.
- Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and wheel-content verification passed.

This strengthens local SQLite append-only enforcement but does not prove that an upstream runner submitted every experiment. External signer/key lifecycle, runner integration, independent inventory completeness audit and multi-host HA/fencing remain outstanding.


## 2026-12-24 — Research experiment inventory bridge acceptance

Source head: `076c0d64d792381a1cab3a01ed5bfcb84388e590`.

- Added `ResearchExperimentRecorder` to mirror algorithm research experiment records into the append-only experiment-family inventory, including SUCCEEDED, FAILED, ABANDONED and EXCLUDED outcomes.
- Inventory mirror failures are explicit and retryable by the same experiment ID; family sealing/attestation must not proceed until the mirror is complete.
- Added six regression tests, including concurrent duplicate submissions across both registries, retry after mirror outage, conflicting retry, failed/abandoned outcomes and timestamp/outcome validation.
- Push security/acceptance #51379952908: SUCCESS — **890 backend tests passed**.
- PR security/acceptance #51379972020: SUCCESS — **890 backend tests passed**.
- Push archive validation #51379953082: SUCCESS.
- PR archive validation #51379972031: SUCCESS.
- Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and wheel-content verification passed.

Scope limitation: algorithm registry and inventory remain separate SQLite stores; this adapter is not a cross-database atomic transaction and only mirrors callers that use it. It does not certify upstream runner/search-branch completeness. Mandatory runner integration, complete lifecycle capture, independent inventory audit, governed signing keys and multi-host HA/fencing remain open. This does not grant strategy execution authority.


## 2026-12-24 — Experiment inventory parity gate and concurrent retry acceptance

Exact source head: `a19c58f021265beddac1fe40d84257a13d9ddb4a`.

- `ResearchExperimentRecorder` now binds each inventory artifact hash to the algorithm candidate's registered code hash and embeds candidate ID/outcome in the canonical experiment result evidence.
- Added a read-only `verify_family_inventory_parity` check comparing recorded algorithm experiments with inventory rows before an external sealing process. It rejects unmirrored or malformed algorithm records and mismatched experiment evidence.
- The parity check is deliberately NOT a sealing authority: the two SQLite databases are read independently, and upstream runner activity may be missing. A runner quiescence barrier and independent completeness audit remain mandatory; the method does not claim cross-database atomicity.
- Eight regression tests cover normal sync, failure/abandonment, retry after mirror outage, conflicting replay, 8-way concurrent duplicate submission, missing inventory mirror, code-artifact binding and invalid metadata.
- Push security/acceptance #51380766575: SUCCESS — **892 backend tests passed**.
- PR security/acceptance #51380781084: SUCCESS — **892 backend tests passed**.
- Push archive validation #51380766671: SUCCESS.
- PR archive validation #51380780841: SUCCESS.
- Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and wheel-content verification passed.

Remaining limitation: this is still an explicit adapter and point-in-time parity check over two separate local SQLite registries. It does not enforce all upstream runner/search paths, establish an atomic freeze across both stores, certify provider data, or grant strategy execution authority. Production runner integration, independent inventory audit, signer governance and HA/fencing remain open.


## 2026-12-24 — Runner wrapper acceptance

Exact source head: `ebdaf67ff987f12bb304ac529f0f93a35f7de75a`.

- Added `ResearchExperimentRecorder.run_experiment`: executes a supplied research callable, records SUCCEEDED results before returning, and records FAILED outcomes before re-raising the original exception. Non-mapping results are recorded as FAILED and rejected. Failure details are stored as exception type plus SHA-256 digest; raw exception messages are not persisted.
- Eight focused integration tests now cover runner success/failure capture, invalid results, inventory mirror retry, concurrent duplicate submission, parity mismatch and artifact binding.
- Push security/acceptance #51381394515: SUCCESS — **895 backend tests passed**.
- PR security/acceptance #51381415238: SUCCESS — **895 backend tests passed**.
- Push archive validation #51381394589: SUCCESS.
- PR archive validation #51381415195: SUCCESS.
- Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and wheel-content verification passed.

The wrapper is an opt-in entry point, not proof all existing runner/search branches use it. Process termination/power loss before the wrapper records completion is not yet captured as ABANDONED. Mandatory runner migration, durable start-event capture, independent inventory completeness audit, signer governance and HA/fencing remain open.

## 2026-12-24 — Durable research-runner start journal and crash recovery

Source head: `fc3a349e9859587de3977929d1adaa361c1d941e`.

- `ResearchExperimentRecorder` now writes a durable `STARTED` journal row to the algorithm registry database and commits it before invoking the opt-in experiment callable.
- Exact duplicate starts are idempotent but cannot execute the body twice; conflicting start metadata is rejected. A completed or already-recorded experiment ID cannot be started again.
- `recover_abandoned` requires a caller-supplied process/lease authority. It only treats the literal boolean `False` as proof that a process is not running; a timeout or ambiguous value never marks a trial abandoned.
- Confirmed abandoned starts are recorded as `ABANDONED` in both registries. If the algorithm result was committed but the second-database inventory mirror was interrupted, recovery reconstructs the mirror from the immutable algorithm record and never reruns the experiment body.
- Five new regression tests cover start-before-execute durability, crash/ABANDONED recovery, ambiguous process-state rejection, duplicate-execution fencing and interrupted mirror recovery.
- Push security/acceptance on exact source head: SUCCESS — **900 backend tests passed**; Python compilation, dependency consistency, pip-audit and production wheel build/content checks passed.
- Push archive validation on exact source head: SUCCESS.

Scope limitation: this remains an opt-in wrapper. Existing `ResearchExperimentQueue`, other runners and upstream search branches have not all been migrated to this journal. The caller-supplied process-state authority and inventory completeness remain external trust boundaries. The two registries remain separate SQLite databases; this does not provide a cross-database atomic commit, global completeness proof, multi-host HA/fencing or production signer governance. Research outputs remain non-executable.

## 2026-12-24 — Durable research-queue lease-attempt evidence

Source head: `8c82f0127b1e5bba72248c18d56d68db1e214920`.

The existing durable `ResearchExperimentQueue` now records a hash of each newly issued lease token and its lease deadline in the append-only `CLAIMED` event. On reclaim, `LEASE_RECLAIMED` also records the prior worker ID, prior lease deadline, prior token hash and an explicit `previous_attempt_fenced` marker, together with the new attempt's token hash/deadline. The raw lease tokens are not persisted in event evidence. This makes each queue attempt and the fencing transition auditable without claiming the prior worker process has physically terminated.

- Exact-head push security/acceptance: SUCCESS — **900 backend tests passed**.
- Exact-head push archive validation: SUCCESS.
- Python compilation, dependency consistency, pip-audit and production wheel build/content checks passed.

A lease expiry is a fencing boundary, not proof of process death. The queue remains research-only, and its attempts are not yet automatically mirrored into the separately governed algorithm/family-inventory registries. Mandatory all-runner inventory integration, independent completeness audit, external signer governance, cross-database atomicity and multi-host HA/fencing remain open.

## 2026-12-24 — Global research queue integrated with family experiment inventory

Exact source head: `cbb8e518b10e5b9654dde0d0d0bfbf7be1eea4c0`.

- `ResearchExperimentQueue.run_one` now accepts an optional `ResearchExperimentRecorder`. When supplied, the trusted runner's validated result or failure is recorded in both the algorithm research registry and append-only family inventory.
- Queue metadata is bound to the durable experiment start record: job ID, worker ID, lease-token SHA-256 and lease deadline. `get_start_event` exposes the immutable-by-convention persisted metadata to an external liveness/recovery authority.
- Each lease attempt gets a distinct experiment ID derived from the job ID and lease token. Thus a reclaimed job does not overwrite the earlier attempt: every actual attempt is represented in the family inventory for multiple-testing accounting, including a stale attempt whose queue result is fenced.
- Runner output validation occurs inside the recorder's execution callable, so provenance/metrics failures are recorded as FAILED rather than being omitted from the experiment family.
- Two integration tests cover successful queue-to-inventory recording and failed runner capture; the stale-worker fencing test also confirms both actual attempts appear as distinct family trials.
- Exact-head push and PR security/acceptance: SUCCESS — **902 backend tests passed**.
- Exact-head push and PR archive validation: SUCCESS.
- Dependency consistency, pip-audit, Python compileall, production wheel build and wheel-content verification passed.

This integration is still opt-in: queue callers must explicitly provide a correctly governed recorder and registered candidate. Other runners/search paths have not all been migrated. Process liveness remains an external authority; lease expiry fences queue writes but does not prove process termination. The algorithm registry and family inventory remain separate SQLite databases, not a cross-database atomic transaction. Independent inventory completeness audit, signer governance and multi-host HA/fencing remain production blockers.

## 2026-12-24 — Signed dataset provenance enforced in recorded global research runs

Source head: `fbbe9a899779f4550a236b76c213a6c1e5591d0e`.

- `DatasetManifest` can carry a signed provider manifest binding provider ID, dataset ID, snapshot ID, content SHA-256, schema SHA-256, retrieval time, available-through time, signer key ID and signature.
- The queue accepts an injected independent signature verifier and explicit trusted-provider allowlist. When signed provenance is present, it is verified at enqueue; when the family-inventory recorder is enabled, it is mandatory and is verified again immediately before runner execution.
- Dataset ID, content hash and point-in-time cutoff must match the signed manifest. The signature manifest is retained in the immutable queue dataset record and copied into the experiment evidence; its manifest digest is bound into the ENQUEUED event and durable experiment start context.
- Queue job identity/dataset/config/seed/creation fields are now protected against direct SQL update, and queue rows cannot be deleted. Append-only events retain the signed manifest digest.
- Legacy non-recorded queue jobs remain backward-compatible: absent provenance is permitted only when no family inventory recorder is used, and canonical serialization preserves idempotent replay of pre-provenance jobs.
- New tests cover untrusted signatures, dataset ID/hash binding, missing provenance, re-verification at execution, queue immutability and provenance digest audit binding.
- Exact source-head push and PR security/acceptance: **907 backend tests passed**; Python compileall, dependency consistency, pip-audit and production wheel checks passed.
- Exact source-head push and PR archive validation: SUCCESS.

Limitations: provider signature validity depends on the injected verifier and externally governed trusted-provider/key policy. A valid signature does not prove upstream dataset completeness or truth. Provenance enforcement is mandatory only for queue runs explicitly integrated with the recorder; legacy research-only queue runs remain available without it. Other runners/search paths are not all migrated.

## 2026-12-24 — Sealed experiment-family admission guard

Source head: `4d9e248375d9f9ee8e654741f52c7a96211f741e`.

- `AppendOnlyExperimentRegistry.is_sealed` reports family state and revalidates the sealed inventory digest/count before trusting a SEALED state.
- `ResearchExperimentRecorder.start_experiment` checks the family state before writing a start event or invoking the runner. New experiments are rejected after a family has been sealed.
- Regression coverage confirms a sealed family refuses new runner execution and does not create a misleading STARTED event.
- Exact-head PR security/acceptance: SUCCESS — **908 backend tests passed**. PR archive validation: SUCCESS. Push archive validation: SUCCESS; push security/acceptance is completing.

This preflight guard was superseded by the atomic active-run slot described in the later active-run/seal coordination section. The same inventory database now serializes begin-run and seal for recorder-integrated trials; cross-database atomicity and universal runner migration remain open.

## 2026-12-24 — Atomic active-run leases close the family-seal race

Exact source head: `f9f08b95e18300a4a2975ee76f661a81dd9e55f2`.

- `AppendOnlyExperimentRegistry.begin_run` atomically acquires a family-scoped active-run slot in the same SQLite database used by `seal`. A family cannot be sealed while any recorder-integrated trial is active; the begin/seal race is serialized by SQLite `BEGIN IMMEDIATE`.
- `complete_run` inserts the immutable inventory record, appends the COMPLETED lifecycle event and closes the active slot in one transaction. Active-run identity is immutable; slots cannot be deleted or reactivated; closure requires an append-only lifecycle event.
- Recorder start now acquires the inventory slot before writing the algorithm-registry STARTED journal. If the process crashes before that journal exists, `recover_orphaned_active_runs` can release the pre-execution slot only after age gating and an external liveness authority returns literal `False`.
- If a durable STARTED event exists, `recover_abandoned` records ABANDONED or resumes an interrupted algorithm-to-inventory mirror. Exact immutable inventory replay remains idempotent after family seal, allowing a final journal marker to be reconciled without changing the sealed inventory.
- Regression tests cover active-run/seal exclusion, exact start-time binding, immutable one-way closure, orphan-slot recovery, duplicate start fencing and post-seal journal reconciliation.
- Exact-head PR security/acceptance: SUCCESS — **915 backend tests passed**; PR archive validation: SUCCESS. Push security/acceptance is completing; push archive validation: SUCCESS.

Scope: this closes the seal race for trials that use `ResearchExperimentRecorder` and the append-only inventory database. It does not make the separate algorithm-registry and inventory SQLite commits a single cross-database transaction. A mirror failure retains the active slot and blocks sealing until recovery succeeds. Process-liveness verification remains external. Other research runners are not all migrated.

## 2026-12-24 — Active-run schema migration verified

Exact source head: `a332e7acc3dab33f86cd438d682a979f9787e050`.

- Added a migration regression test for databases created with the earlier active-run table shape (before the `active` state column). Initialization adds the state column and installs the one-way lifecycle triggers before new runs are accepted.
- The migrated database successfully acquires, completes and audits a run using the same STARTED/COMPLETED lifecycle.
- Exact-head push and PR security/acceptance: SUCCESS — **916 backend tests passed**.
- Exact-head push and PR archive validation: SUCCESS.
- Python compileall, dependency consistency, pip-audit and production wheel build/content checks passed.

Documentation correction: the earlier sealed-family preflight guard has been superseded for recorder-integrated runs by the atomic active-run slot in the inventory database. The local begin/seal race is now serialized; cross-database algorithm/inventory atomicity and universal runner migration remain open.

## 2026-12-24 — Every experiment outcome is bound to its durable start context

Exact source head: `39ccfe01c204f9747a08440c6567e86544a20be5`.

- `record_completed` now retrieves the durable STARTED event and validates candidate, family, dataset hash/cutoff, config hash, artifact hash, actor and exact start timestamp before recording an outcome.
- The recorded evidence embeds the exact `_experiment_execution_context` from the start journal. Queue attempts now persist the full signed dataset manifest fields—not only its digest—in that context, so SUCCEEDED, FAILED and ABANDONED outcomes retain the same provenance and lease metadata.
- Caller-supplied execution context cannot override or forge the persisted context. A mismatch fails before the algorithm record or inventory write; the active slot remains held.
- Exact-head push and PR security/acceptance: SUCCESS — **917 backend tests passed**.
- Exact-head push and PR archive validation: SUCCESS.
- Compileall, dependency consistency, pip-audit and production wheel build/content checks passed.

The direct completed-record compatibility path without a STARTED event remains for imported/manual historical records; it does not provide the in-flight active-run guarantee. All live research execution paths must use the recorder wrapper or equivalent durable start protocol. Cross-database atomicity between algorithm and inventory SQLite stores remains unresolved.

## 2026-12-24 — Durable STARTED event is mandatory by default

Exact source head: `495b3be63afc51a2986cf7d910aa34b8671c7224`.

- `record_completed` now rejects a result without a matching durable STARTED event by default. Historical/manual imported records must explicitly pass `allow_unstarted_legacy=True`; that path does not acquire an active-run lease and is not a live execution path.
- The default execution path verifies the persisted start identity and carries its immutable context into the result evidence. This prevents a caller from silently bypassing the active-run/seal coordination.
- Exact-head PR security/acceptance: SUCCESS — **918 backend tests passed**. PR archive validation: SUCCESS. Push archive validation: SUCCESS; push security/acceptance is completing.

The explicit legacy switch is retained only for historical/imported completion records. Production/live runners must use `run_experiment` or the equivalent durable start protocol.



## 2026-12-24 — Durable crash recovery and backtest runner capture

Exact source head: `310ff366a52288272d25645f67ca1d990bf5a977`.

- Added a durable `STARTED` journal before user experiment code runs. It binds candidate/family, dataset hash and cutoff, config/code hashes, actor, start time and bounded execution context.
- Added age-gated recovery that requires an external liveness authority to return the literal `False`; timeout alone never marks a run abandoned. Confirmed dead starts are recorded as `ABANDONED`; an interrupted algorithm-to-inventory mirror is resumed from the immutable algorithm result without rerunning the experiment.
- Added an explicit recovery path for inventory leases acquired before a durable start event; release still requires age gating and independently confirmed process absence.
- Added `ResearchExperimentRecorder.run_backtest`, a concrete capture entrypoint around the repository's research-only backtester. It persists bounded summary metrics and normalizes an infinite profit factor (no gross loss) to a null value with an explicit status, keeping JSON evidence finite.
- Exact-head push and PR security/acceptance both passed **919 backend tests**. Push and PR archive validation both passed.
- Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel-content verification passed.

These are research/PAPER engineering controls, not production runner migration. The adapter remains opt-in; not every upstream search path is proven to use it. Algorithm and inventory registries remain separate SQLite stores, not one cross-database atomic transaction. The external process-liveness authority, independent inventory-completeness audit and signer/key governance remain production requirements. PR remains Draft/Open/unmerged; live trading and recovery importer remain disabled.


## 2026-12-24 — Research queue recorder is fail-closed by default

Exact source head: `5e36742086f5ded2f24a4cbb09d79165d64daf1c`.

- `ResearchExperimentQueue` now requires a concrete `ResearchExperimentRecorder` by default before claiming or executing a job. A missing or structurally forged recorder is rejected before queue claim, leaving the job QUEUED and the runner untouched.
- The legacy unrecorded mode is an explicit constructor opt-out (`require_experiment_recorder=False)); it is used only by compatibility-focused tests and must not be selected for complete family-wide multiple-testing research.
- Exact-head push and PR security/acceptance both passed **921 backend tests**. Push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel-content verification passed.

This closes the default bypass at the research queue boundary, not universal integration of every possible custom runner. The recorder remains a separate opt-in dependency for any custom execution path; independent inventory completeness, external liveness authority, signer/key governance and cross-database atomicity remain open.


## 2026-12-24 — Queue lease reclaim now preserves prior trial identity

Exact source head: `e15b42fb859857c0835224ec49142959686e1644`.

- A `LEASE_RECLAIMED` event now includes the deterministic experiment ID derived from the previous lease token, in addition to the previous token digest and fencing metadata.
- This lets an external liveness/recovery authority correlate a reclaimed queue attempt with its durable STARTED record and decide whether it is still running or can safely be marked ABANDONED. The event stores no raw lease token.
- A regression test verifies the previous attempt ID resolves to its exact durable start context, while preserving the existing stale-worker fencing and family inventory parity checks.
- Exact-head push and PR security/acceptance both passed **921 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

This improves audit/recovery correlation but does not itself decide process liveness or automatically abandon the prior attempt. The injected external liveness authority remains required.


## 2026-12-24 — Queue completion timestamps reflect actual completion

Exact source head: `b119a90f3153114eb7c57d5b672a2f5fc1984ac8`.

- `ResearchExperimentQueue.run_one` now records `updated_at` and terminal queue-event `created_at` using a validated completion timestamp after runner execution, rather than reusing the original claim timestamp.
- The completion clock is injectable for deterministic testing and is validated as timezone-aware before final state commit.
- Exact-head push and PR security/acceptance both passed **922 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel-content verification passed.

This corrects queue audit chronology; it does not change the independent experiment recorder's start/end clock or lease semantics.


## 2026-12-24 — Durable experiment journal, parity and attestation binding

Exact source head: `255d75dff1830796b26a5b4bff2686da232c64d5`.

- The durable experiment STARTED journal is now database-guarded: immutable experiment identity/payload, no deletion, insert-only STARTED state and one-way STARTED→COMPLETED transition.
- Family inventory parity now requires each algorithm experiment to have either a matching COMPLETED durable start event (candidate/family/experiment/dataset/config/artifact/actor/context and completion timestamp all bound) or an explicit legacy-import marker. Unstarted direct algorithm rows and incomplete/mismatched journals block parity.
- Historical imports made through the explicit legacy path are marked `_legacy_import`; callers cannot supply this marker themselves.
- `attest_sealed_experiment_family` now requires the exact `ResearchExperimentRecorder` bound to the same inventory registry, verifies algorithm/inventory parity, and requires the parity count to equal the sealed inventory count before signing.
- Added regression coverage for immutable journal transitions, incomplete journal rejection, legacy-import marking, unmirrored algorithm experiments, and parity-gated family attestation.
- Exact-head push and PR security/acceptance both passed **926 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

Limitations: the parity check reads two independent SQLite stores and is point-in-time, not an atomic cross-database freeze. Upstream runners must be quiesced and an independent inventory barrier obtained before family sealing/signing. A signature still authenticates the signer’s statement; it does not independently prove upstream trial completeness.


## 2026-12-24 — Market-data ingestion, failover and daily-update recovery hardening

Exact source head: `69b0c37bfa4122084d7d8a43034d7e01b3d168d0`.

- Tightened `OHLCVBar`, `DataBatch` and `BarRequest` validation: canonical identifiers, timezone-aware timestamps, finite non-bool numeric values, literal boolean market flags, valid SHA-256/row counts, normalized row order and duplicate-key rejection.
- `sync_provider` now rejects duplicate bars and partial requested-code coverage before any write. Persisted SQLite flags are validated as 0/1 and restored as booleans; calendar writes/queries validate source IDs, date rows and lowercase SHA-256.
- Failover now occurs only for classified transport failures or empty responses. Data-contract errors propagate without fallback; AkShare transport errors are wrapped and redacted. Unexpected provider exception messages are not persisted in daily-update history.
- Daily-update idempotency keys bind the as-of date, complete security universe, date range, adjustment basis, expected sessions, provider priority, market-store path and run label. The report persists the provider batch SHA-256.
- Added liveness-gated stale-run recovery. Only a literal `False` from an external process-liveness authority can mark a stale run failed; a late worker cannot overwrite the recovered terminal state.
- Exact-head push and PR security/acceptance both passed **946 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

Remaining boundary: tests use controlled/fake provider responses; no live AkShare connectivity, authenticated provider snapshot completeness, independently verified exchange calendar or production data SLA has been established. Strict requested-code coverage may reject legitimately inactive/unlisted instruments; callers must scope requests correctly. Broker sandbox and production deployment remain separate gates.


## 2026-12-24 — Signed provenance bridge from daily market-data updates

Exact source head: `3c53829e9260fce9e7b1611d7778633b3acd50be`.

- Added a versioned canonical OHLCV schema descriptor and SHA-256; the schema digest participates in daily-update idempotency and signed snapshot manifests.
- Daily-update reports now persist the provider batch SHA-256, latest returned bar timestamp (`available_through`) and actual completion/retrieval timestamp.
- Added `sign_daily_update_snapshot`: it only signs a successful, coverage-complete report that exactly matches the durable `UpdateRunStore` record. It binds provider ID, internal snapshot/run ID, batch digest, canonical schema digest, availability/retrieval times and externally governed signer key ID.
- A caller-created or modified report cannot be signed unless it matches the persisted run record. Future availability timestamps are rejected by `SignedDatasetManifest` validation.
- Exact-head push and PR security/acceptance both passed **949 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

Boundary: this helper creates a signed statement from recorded ingestion evidence; it does not prove provider truth, upstream completeness, exchange-calendar correctness or signer-key governance. The signer/verifier and trusted provider allowlist remain external controls.



## 2026-12-24 — Research queue enforcement, persisted data provenance and backtest metric validation

Exact source head: `47303db34e0aebaa2bf1ad166d5a3ce8cfca48de`.

- The global research queue now requires a `ResearchExperimentRecorder` by default. A queue invocation without the recorder is rejected before claiming work; the job remains `QUEUED` and the runner is not executed. Legacy/untracked mode remains an explicit opt-in for isolated tests and controlled migration only.
- Daily-update dataset signing now requires the exact report to match the durable `UpdateRunStore` record, with successful status, complete coverage, provider identity, batch SHA-256 and persisted retrieval/availability timestamps. Forged or detached reports are rejected.
- The research backtest wrapper now validates semantic ranges in addition to numeric finiteness: positive initial cash, non-negative ending assets, bounded win rate/drawdown, non-negative fees/slippage/profit factor, return lower bound, and closed-trade count consistency. Invalid backtest metrics are captured as a durable `FAILED` experiment before the original validation error is raised.
- Exact source-head push and PR security/acceptance workflows passed; push and PR archive validation passed. **950 backend tests passed**. Dependency consistency passed, pip-audit reported no known vulnerabilities, compileall passed, the production wheel built successfully and its 72 entries were verified.

This remains a PAPER/research engineering candidate. The queue recorder requirement is a default application guard, not proof that every external runner or process is migrated. Provider signer/key governance, upstream trial completeness, independent inventory audit, cross-database atomicity and multi-host HA/fencing remain open. PR #2 remains Draft/Open/unmerged; live trading and reconciliation importer remain disabled.



## 2026-12-24 — Signed runner quiescence barrier for family-wide research attestation

Exact tested source head: `b151273e80633038cd690e71ff0ad3929fc3297a`.

- Added `RunnerQuiescenceAttestation`, an independently signed runner-controller proof binding family ID, sealed inventory digest/count, registered runner-inventory digest, barrier ID and an exact zero-active-run count.
- Family attestation creation now requires a separate verifier to validate that barrier against the exact sealed inventory before the family signer can sign. The family signature binds the barrier digest, so later admission/ranking verifies the signed linkage.
- Barrier validity is bounded to a maximum 15-minute lifetime; expired, future-dated, mismatched, non-zero-active-run or invalid-signature proofs fail closed.
- Tests cover valid binding, inventory mismatch, verifier rejection, active-run rejection and expiry limits.
- Exact-head push and PR security/acceptance both passed **952 backend tests**; push and PR archive validation passed. Dependency consistency passed, pip-audit found no known vulnerabilities, compileall passed, production wheel built and 72 entries were verified.

The barrier proves only what the trusted runner controller attests about its registered runner inventory; it does not independently prove that every external/custom runner or search path was registered or reported every trial. Independent upstream completeness audit, runner-controller governance, signer/key governance, cross-database atomicity and multi-host HA/fencing remain open. PR #2 remains Draft/Open/unmerged; live trading and reconciliation importer remain disabled.

## 2026-12-24 研究队列过期租约恢复门禁

- 源码提交：`2eb31ee9cfc9d189db7d3761e96a926ff4e04ef4`；测试修正提交：`10a89dd0dc7b2bd42ecd92c0931457768ce7631f`。
- `RUNNING`任务租约过期不再自动允许接管。只有注入独立Worker状态验证器，并对原`worker_id`与原始`lease_token`明确返回字面值`False`，才允许接管；缺少验证器、状态不确定或验证异常均拒绝接管。
- 事件字段改为`previous_attempt_commit_fenced`，明确表示旧队列提交被令牌隔离，不声称旧进程已被终止。
- 回归测试覆盖无验证器拒绝接管、非字面值`False`拒绝接管、确认停止后允许接管，以及原Worker仍运行时拒绝抢占。
- 精确提交`10a89dd0dc7b2bd42ecd92c0931457768ce7631f`：Push/PR安全验收均通过，后端**954项测试通过**；Push/PR归档验证均通过；依赖一致性、pip-audit、compileall、生产wheel构建及72项wheel内容验证通过。
- 限制：验证器必须由部署环境提供可信、独立的Worker/租约状态权威；当前仓库不提供跨主机进程终止或HA fencing 服务。SQLite单机边界不变，不能据此宣称exactly-once或生产级多主机恢复。PR #2仍Draft/Open/unmerged；实盘交易与对账恢复导入器保持关闭。


## 2026-12-24 — Final queue test correction and exact-head revalidation

Latest tested branch head: `10a89dd0dc7b2bd42ecd92c0931457768ce7631f`.

- Corrected two legacy queue tests to configure explicit untracked compatibility mode on the queue instance, rather than passing a constructor option to `run_one`. Runtime default remains recorder-required and fail-closed.
- Exact-head push and PR security/acceptance both passed **954 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.
- Runner quiescence proof and family attestation changes remain included: independent signed zero-active-run barrier, exact sealed inventory binding, 15-minute maximum validity, and barrier digest bound into the family signature.

This is a test-fixture correction plus exact-head revalidation; it does not relax the queue's default recorder requirement or any production safety boundary.

## 2026-12-24 Unified-ledger database identity hardening

- Source commit `3ba8d98d8e5efd056c6e59d4cf0f37ecb6ca6233`: `UnifiedFillCoordinator` now rejects `:memory:` / per-connection in-memory database configurations and canonicalizes the supplied persistent SQLite path before constructing budget, order and accounting ledgers. This closes a configuration that could not satisfy the documented shared-database transaction invariant.
- Test commit `3eef74acf16ff9982305a0274ed2ed8d114ed463`: added tests proving memory databases fail closed and all child ledgers receive the same canonical database path.
- Exact tested head `679a4b937579a324642436c989d28d5fb60a61d2`: push and PR security/acceptance passed **956 backend tests**; push and PR archive validation passed. Existing runner-quiescence hardening is included.
- Scope boundary: this hardens the existing PAPER unified-fill transaction's database identity only. It does not implement the disabled reconciliation recovery commit coordinator, does not create or consume recovery receipts/nonces for missing fills, and does not authorize quarantine resolution or account unlock. Cross-host HA/fencing and independent full-account review remain open.


## 2026-12-24 — Unified ledger database identity hardening

Exact tested source head: `74ff1ba40477e83f2b14bc7ec143b85483f952f9`.

- `UnifiedFillCoordinator` now accepts only `str`/`Path` persistent database paths, rejects `:memory:` and SQLite URI aliases (including shared-cache memory URIs), rejects malformed path strings, and canonicalizes the path to one resolved absolute filesystem location.
- The same canonical database path is passed to the risk-budget, order-lifecycle and accounting ledgers, preventing accidental per-connection in-memory databases from splitting what is intended to be a single SQLite transaction.
- Tests cover memory/URI rejection, invalid path input types and canonical shared-path identity across all sub-ledgers.
- Exact-head push and PR security/acceptance passed **957 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

This hardens the single-file atomic PAPER posting foundation. It does not implement or enable the quarantined-fill recovery importer; the recovery commit protocol remains non-executable, and no nonce is consumed, no reservation is released and no account is unlocked.

## 2026-12-24 统一成交回执与单笔已实现盈亏交叉核验

- 源码提交：`5b1c6661ba7235d14f28026b913a24b9dd0fb3dc`；回归测试提交：`a0dfd4daca2c4a4e419303db8309dda7c6e66854`；测试夹具修正：`151f14d22b2b5ea2038da22a7d4a9c478553df11`。
- `UnifiedFillCoordinator.audit_account()` 现在将每笔会计成交的 `realized_pnl` 与不可变统一成交回执中的同一字段直接比较；即使攻击者同时篡改成交明细和账户累计值，使二者仍然相等，也会因回执不匹配触发 `MISMATCH` 并锁定账户。
- 新增回归测试覆盖单笔成交盈亏与账户累计盈亏同时被篡改的情形。
- 精确源码头 `151f14d22b2b5ea2038da22a7d4a9c478553df11`：Push/PR安全验收均通过，完整后端 **980 项测试通过**；Push/PR归档验证均通过；依赖一致性、pip-audit（未发现已知漏洞）、Python编译、生产wheel构建及72项wheel内容检查通过。
- 本项属于 PAPER 账本内部一致性强化，不构成独立券商对账、外部审计或生产认证。PR #2仍为Draft/Open/未合并；实盘交易和隔离成交恢复导入器继续关闭。

## 2026-12-24 统一成交账本现金与持仓重建审计

- 源码提交：`110831368894ca8a80ab9762e9689c7da34ecee4`；完整买入/卖出生命周期回归修正：`1864dc1c91f79517a4aa396ece165683911200df`。
- `audit_account()`现在以不可变统一成交回执为依据，从账户初始现金重建所有买卖成交后的现金余额，并以订单方向/证券和回执数量重建净持仓；与会计账户现金及FIFO批次汇总不一致时触发`MISMATCH`并锁定账户。
- 新增现金余额篡改、FIFO批次数量篡改回归测试；将全卖测试改为先经统一成交事务建立真实买入批次，再执行次日卖出，避免把无来源的手工种子批次误当成可审计成交。
- 精确测试头`1864dc1c91f79517a4aa396ece165683911200df`：Push/PR安全验收均通过，完整后端**982项测试通过**；Push/PR归档验证均通过；依赖一致性、pip-audit（无已知漏洞）、编译、生产wheel构建及72项wheel内容验证通过。
- 该重建依赖账户初始现金和统一成交回执，不等于券商现金/持仓独立对账；企业行动、外部资金划转及生产级开仓持仓导入仍需独立来源事件与治理。PAPER边界不变，实盘及恢复导入器继续关闭。

## 2026-12-24 统一成交回执驱动的现金、净持仓与FIFO成本审计

- 源码增量：`110831368894ca8a80ab9762e9689c7da34ecee4`（现金与净持仓重建）、`707cfe559f0e1cb71fc7e596896c084824a8cd47`（初始现金绑定不可变开户事件）、`59b3c3e4fff026f5d859e5430130619b3ce53ad2`（FIFO批次身份和单位成本绑定买入回执）。
- 内部审计从不可变`ACCOUNT_OPENED`事件取得初始现金，并与账户初始现金字段核对；再以统一成交回执重建现金余额和证券净数量，与会计账户及FIFO批次比较。
- 每个现存FIFO批次还必须对应有效的统一买入回执，核对批次ID、证券、买入日期、单位成本及数量上限。无来源批次或成本/身份被篡改均触发`MISMATCH`和账户锁定。
- 回归测试覆盖账户现金、开户初始现金、FIFO批次数量和单位成本篡改；全卖测试通过真实统一买入和次日卖出建立完整账本链路。
- 精确测试头`59b3c3e4fff026f5d859e5430130619b3ce53ad2`：Push/PR安全验收均通过，完整后端**984项测试通过**；Push/PR归档验证均通过；依赖审计未发现已知漏洞，Python编译、生产wheel构建及72项wheel内容验证通过。
- 该审计仍是单机PAPER账本内部一致性，不是券商独立现金/持仓对账。企业行动、外部资金划转及生产开仓持仓导入仍需受治理来源事件。实盘与隔离成交恢复导入器保持关闭。

## 2026-12-24 不可变会计入账事件与成交回执交叉核验

- 源码提交：`7f49dff87cc1a13b282e1c62dd1f5e26f8f29959`；事件字段边界修正：`3bf9321bbae9f70e2025d727eac501cf3a81a321`、`b5ed7333ac2d7867d93a690b9e37b658a5310e61`。
- `audit_account()`现在要求每笔统一成交回执恰好对应一条不可变`UNIFIED_FILL_POSTED`会计事件；缺失、重复、JSON畸形或关键成交/金额/风险字段不一致均触发`MISMATCH`并锁定账户。
- 新增重复追加同一成交事件的回归测试，防止append-only事件流重复记录同一成交。
- 精确测试头`b5ed7333ac2d7867d93a690b9e37b658a5310e61`：Push/PR安全验收均通过，完整后端**985项测试通过**；Push/PR归档验证均通过；pip-audit未发现已知漏洞，编译、生产wheel构建及72项wheel内容验证通过。
- 此项只证明单机PAPER内部事件与成交回执的一致性，不替代券商独立对账、WORM或生产级不可篡改存储。实盘和隔离成交恢复导入器保持关闭。

## 2026-12-24 不可变会计事件现金流水连续性审计

- 源码与回归测试同批提交：4d1dafc9c9c5de1a785b2e11db8cc961983b37b0。
- UnifiedFillCoordinator.audit_account()进一步按不可变会计事件ID顺序重放现金流水：首笔事件的cash_before必须等于不可变开户初始现金；每笔买卖的现金变化必须与方向、数量、价格和费用相符；下一笔cash_before必须衔接上一笔cash_after。
- 新增在测试中模拟绕过append-only触发器并篡改现金流水起始余额的回归测试；审计必须报告现金流水断链并锁定账户。
- 精确源码头4d1dafc9c9c5de1a785b2e11db8cc961983b37b0：Push/PR安全验收均通过，完整后端986项测试通过；Push/PR归档验证均通过；依赖审计未发现已知漏洞，Python编译、生产wheel构建及72项wheel内容验证通过。
- 此项继续属于单机PAPER内部账本一致性验证，不构成券商独立对账、WORM或生产认证。实盘与隔离成交恢复导入器保持关闭。

## 2026-12-24 策略适应证据追加式与参数边界强化

- 源码与回归测试同批提交：f440234fbaaeab70c18f33da9ec3d7a5fe693ba7。
- StrategyEvidenceStore新增UPDATE/DELETE阻断触发器，策略表现依据只能追加，防止历史训练/验证/测试观察被普通SQL修改或删除。
- TradeObservation拒绝bool伪装数值、无效时间对象和非法分区类型；权重提案入口拒绝bool权重/步长、非有限数值、非正整数或bool样本阈值，并验证存储对象及策略标识。
- 精确源码头：Push/PR安全验收均通过，完整后端989项测试通过；Push/PR归档验证均通过；依赖审计无已知漏洞，Python编译、生产wheel构建及72项内容检查通过。
- 追加式SQLite触发器属于应用内防误改约束，不等于外部WORM/防管理员篡改存储；策略权重调整仍只是研究建议，不自动改变线上权重或授予交易权限。


## 2026-12-24 — Research runner and accounting-scope inventory (audit, not acceptance)

A targeted source inventory confirmed the following repository-owned execution surfaces:

- `ResearchExperimentQueue.run_one` is the governed queued-run entrypoint. Its default configuration requires a concrete `ResearchExperimentRecorder` before a job is claimed; lease recovery also requires an injected worker-liveness authority.
- `ResearchExperimentRecorder.run_experiment` is the durable STARTED/completion wrapper, and `run_backtest` is the governed wrapper around the research-only `EventBacktester`.
- `EventBacktester.run` remains a low-level engine method. It does not itself enforce experiment registration; callers requiring family-wide multiple-testing evidence must use the recorder wrapper.
- `ResearchExperimentQueue(require_experiment_recorder=False)` remains an explicit compatibility escape hatch. It is exercised by compatibility tests. A complete deployment-level inventory proving that no external/custom caller selects this mode has not been established; therefore full runner migration is **not certified**.
- The experiment recorder mirrors into separate algorithm and family-inventory SQLite stores. Its parity check is point-in-time and is not a cross-database atomic barrier.

Accounting scope was also checked against the current persistent PAPER ledger schema and module inventory:

- The ledger currently establishes accounts through `ACCOUNT_OPENED` and posts fills through the unified fill transaction/event path.
- No dedicated governed cash-deposit/withdrawal, dividend, split/reverse-split, rights issue, merger, delisting cash-out or other corporate-action posting API was identified in the audited accounting module inventory.
- The existing fill-based cash/position reconstruction must not be bypassed by ad-hoc SQL or by inserting unmodeled events. Until a unified event model, replay/audit semantics, idempotency keys, source evidence and tests are implemented, external cash movements and corporate actions remain unsupported in the PAPER accounting ledger.

No code was changed and no new tests were run for this inventory note. It records verified scope and unresolved work; it is not an acceptance claim. The reconciliation importer remains disabled, live trading remains disabled, and PR #2 remains Draft/Open/unmerged.


## 2026-12-24 PAPER现金与公司行动计算精度加固

- 源码与回归测试同批提交：`776c84af30f0318b2d42ea2210bb1ec9f716378c`。
- `corporate_action_math` 的资金划转、现金分红和拆股成本基础运算改为显式高精度Decimal上下文，避免Python默认Decimal精度导致大额或高小数位输入发生静默舍入。
- 输入金额增加有效位数与指数边界；数量、拆股比例增加有界整数约束；批次ID和证券标识拒绝前后空白及控制字符。
- 新增4项回归测试，覆盖大数现金精度、分红乘法精度、拆股成本基础精度，以及超范围指数/数量和非规范批次标识。
- 精确源码头 `776c84af30f0318b2d42ea2210bb1ec9f716378c`：Push安全验收 #51511478791、PR安全验收 #51511483985、Push归档验证 #51511478787、PR归档验证 #51511483988 全部成功；完整后端 **1,006项测试通过**；依赖一致性通过；pip-audit未发现已知漏洞；Python编译通过；生产wheel构建通过，**73项wheel内容验证通过**。
- 该模块仍然是纯计算层，无数据库写入、无账务入账权限。高精度运算限定在明确的输入位数/指数范围；循环小数的单位成本按50位精度表达，同时保留总成本基础为精确权威值。
- 本项不实现资金划转/公司行动的不可变事件写入、双人身份认证、券商来源验证或账户现金/持仓重放。实盘交易及隔离成交恢复导入器保持关闭；PR #2仍为Draft/Open/未合并。


## 2026-12-24 PAPER账务事件契约与双人审批验证边界

- 源码提交：`a4cf553eed7d2726b36180707b92b784fcc0d34d`；事件类型严格校验修正：`82c0d1fbe27bb64d997b7951cdf25de37fa8406c`。
- 新增纯契约模块 `qiyun.accounting_event_contract`：定义不可变账务事件封套，绑定事件/账户/事件类型、来源命名空间与来源事件ID、币种、有效时间、原始来源字节摘要、数量/现金变化、来源序列、签名者及规范化条款。
- 同一来源命名空间+来源事件ID生成幂等身份；同一来源身份但事件内容不同会产生不同规范摘要，供未来写入器检测冲突。条款映射递归冻结，拒绝浮点金额、非有限数值、越界数量、非规范标识和超大证据载荷。
- 来源证据验证要求注入独立验证器、可信签名密钥allowlist，且验证器必须返回literal `True`。
- 双人审批验证要求恰好两名不同审批人、均不同于发起人；两份审批绑定同一请求SHA-256、有效时间窗、不同nonce，并由注入验证器逐一验证且必须返回literal `True`。
- 新增10项契约回归测试，覆盖来源幂等身份/内容冲突、递归不可变条款、事件语义、类型/时间/金额边界、来源签名验证、审批人区分、请求摘要绑定、过期和nonce重放。
- 精确源码头 `82c0d1fbe27bb64d997b7951cdf25de37fa8406c`：Push安全验收 #51511887147、PR安全验收 #51511894979、Push归档验证 #51511887175、PR归档验证 #51511895009 全部成功；完整后端 **1,016项测试通过**；依赖一致性通过；pip-audit未发现已知漏洞；Python编译通过；生产wheel构建通过，**74项wheel内容验证通过**。
- 重要边界：此模块只定义/验证数据契约，不连接身份提供方、不持久化审批nonce、不提供数据库写入、不消费来源序列、不执行资金/持仓变更，也不证明签名者或上游来源真实可信。双人审批的生产身份认证、nonce持久化防重放、来源密钥治理、同库原子写入及完整账务重放仍未实现。
- PR #2继续保持Draft/Open/未合并；实盘交易及隔离成交恢复导入器继续关闭。


## 2026-12-24 账务事件金额语义与持仓变更边界

- 源码增量：`22ebbf9e89c65e8223018dfe1eed3997669da4c3`、`56926b37233021cdbfb75d4fad8b3d64642e8db5`。
- 现金入金/出金事件现在必须在规范条款中分别提供十进制字符串principal和fee，事件cash_delta必须与principal-fee或-(principal+fee)精确相等；现金划转事件不得同时携带证券或持仓数量变更。
- 现金分红事件必须绑定证券、合资格数量、每股税前金额、税前总额、预扣金额和税后净额；验证总额=数量×每股金额、净额=总额-预扣、现金变化=净额。允许合法的零净额情形，但不推断税率或税收政策。
- 拆股/合股/送股事件要求证券标识、正整数比例，且不得混入现金变化或未计算的持仓数量变化。权利发行、合并、退市结算等未完成语义定义的类型明确拒绝。
- 精确源码头 `56926b37233021cdbfb75d4fad8b3d64642e8db5`：Push/PR安全验收和Push/PR归档验证四项工作流全部成功；完整后端 **1,020项测试通过**；依赖一致性、编译和生产wheel构建通过；pip-audit未发现已知漏洞；74项wheel内容验证通过。
- 仍是纯契约验证，不执行账务写入、不校验可用现金/预留资金、不持久化审批nonce、不认证真实身份/外部来源，也不重放现金和FIFO持仓账本。所有实际入账仍待统一原子写入器和完整审计。


## 2026-12-24 — Atomic PAPER cash-event posting and durable dual approval

Implemented in `UnifiedFillCoordinator.post_accounting_event`:

- Cash deposits, withdrawals and cash dividends are now posted through a single `BEGIN IMMEDIATE` SQLite transaction against the same shared PAPER database as the accounting/fill ledgers.
- The transaction atomically writes the append-only accounting event, updates account cash, stores the idempotency receipt, persists original signed source bytes/signature, and consumes both approval nonces with the approval identities, signatures and validity timestamps.
- Source identity is unique by namespace + source event ID; exact retries return the prior receipt, while changed payload under the same source identity is rejected.
- Optional source sequence values must increase monotonically per account/source namespace. Duplicate or stale sequence values fail closed.
- Both approvers must be distinct and different from the initiator, approve the exact canonical event digest, pass the injected verifier, and use distinct durable nonces. Approval lifetime is capped at 15 minutes.
- Source verifier must return literal `True`; trusted source key allowlist is required. Event timestamps cannot be future-dated.
- Withdrawals cannot reduce ledger cash below zero; dividend eligible quantity must equal the current PAPER lot quantity for the instrument.
- Share actions (split/reverse split/bonus), rights, merger and delisting events remain blocked from posting until FIFO lot transformation and replay are implemented.

Audit integration:
- Internal account audit replays unified fills and cash events in event-ID order and compares the result with the account cash balance.
- It cross-checks event receipts, original source payload SHA-256, signer/signature evidence and exactly two immutable approval nonce receipts per posted event.
- Source evidence, event receipts and approval nonce journals are protected by SQLite no-update/no-delete triggers.
- Added regression tests for successful deposit, exact idempotent retry, conflicting source identity, reused nonce, overdraft, invalid verifier result, dividend position entitlement, monotonic source sequence, approval expiry, immutable evidence and transaction rollback.

Exact tested source head: `3b50f1b369ec1e866ecef97e5525ded24304b2dd`. Push security/acceptance and archive validation passed; **1,029 backend tests passed**; dependency consistency, pip-audit, compilation, production wheel build and all **74 wheel entries** passed.

Scope remains PAPER/single-host SQLite. Injected verifiers are trust boundaries, not a production identity provider or KMS/HSM. This does not establish external source truth, multi-host/HA atomicity, independent broker reconciliation, tax policy or WORM storage. Corporate-action share-lot mutation is not enabled. No live trading authority or recovery importer is enabled.

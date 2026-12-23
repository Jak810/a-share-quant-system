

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

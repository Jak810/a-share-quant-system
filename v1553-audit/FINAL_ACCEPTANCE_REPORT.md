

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

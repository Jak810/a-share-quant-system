

## 21. Recovery manifest recursive immutability — 2026-12-23

At source head `bf980c389ae15d2a6486ee69654eff63a286a7ed`, the non-executable recovery commit proposal now recursively freezes its ledger-impact preview: nested mappings are exposed as read-only mappings and nested lists as tuples. Preview mapping keys must be strings before canonicalization. A regression test verifies that neither top-level nor nested mutation can alter the proposal after its digest is derived.

All four GitHub Actions workflows passed on this exact head:
- Push security/acceptance #51364499730: SUCCESS; **859 backend tests passed**.
- Pull-request security/acceptance #51364512004: SUCCESS; the same complete suite passed **859 tests**.
- Push archive validation #51364499771: SUCCESS.
- Pull-request archive validation #51364512000: SUCCESS.
- Python compileall, dependency consistency, pip-audit (no known vulnerabilities), production wheel build and 69-entry wheel validation passed.

This is an integrity improvement to the review manifest only. It does not implement a database-backed recovery coordinator, recovery receipt store, atomic nonce consumption, quarantine posting, reservation release or account unlock. The importer remains disabled and the release remains PAPER/reference only.

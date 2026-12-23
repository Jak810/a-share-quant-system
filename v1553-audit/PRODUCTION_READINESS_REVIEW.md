

## Recovery manifest immutability and latest verification — 2026-12-23

Source head: `bf980c389ae15d2a6486ee69654eff63a286a7ed`.

The recovery proposal's impact preview is now recursively immutable after digest construction; nested mappings cannot be assigned and nested lists are converted to tuples. Non-string mapping keys are rejected. One regression test covers mutation attempts at multiple nesting levels.

Verification at this exact head:
- Push and PR security/acceptance: SUCCESS; **859 backend tests passed**.
- Push and PR archive validation: SUCCESS.
- Compileall, dependency consistency, pip-audit, production wheel build and 69-entry wheel verification: PASS; no known dependency vulnerabilities reported.

Scope remains deliberately limited: this proposal is not an executable recovery coordinator. No recovery writes, nonce consumption, quarantine resolution, UNKNOWN reservation release or account unlock are enabled. Broker trust, production identity, KMS/HSM, WORM, multi-host fencing/HA and independent full-account review remain blockers. PAPER-only and live gate closed.

# 2027-01-01 consolidated gap-closure status

This report records the implementation boundary after the consolidated patches.
It is a research/PAPER acceptance record only. No broker connection, production
deployment, live order authority, or automatic strategy admission is enabled.

| Issue | Delivered in patch | Remaining acceptance | Status |
|---|---|---|---|
| #13 point-in-time security master | Candidate-grade scan wrapper hashes the full master + effective-dated attribute snapshot and verifies signed manifest, trusted provider, content hash and availability time. The production-facing full-market screen now requires this verified entry and exposes provenance hashes in its result; no caller boolean can substitute for the manifest. | A real provider, trusted key distribution/rotation and licensed authoritative history (including delisted names) must be configured and independently verified. | PARTIAL |
| #14 global source discovery | Crossref, arXiv and GitHub adapters expose page cursors. SQLite sweep runner adds durable checkpoints, idempotent inbox ingestion, bounded retries/backoff, interval schedules and restart-safe page replay. | Production scheduler deployment, source quota monitoring and broader institutional/official source adapters still require operational configuration. | PARTIAL |
| #15 dividend accounting | Closed-tranche total-return realized P&L includes net dividend entitlement; price-only realized P&L is separately reported. Corporate-action identity is scoped by security + action ID, and receivables retain action/security identity until payable-date cash settlement. | Authoritative corporate-action feed and external ledger reconciliation remain unavailable. | PARTIAL |
| #16 call auction | Auction fills require an explicit per-security/per-session SessionSpec and the evidence record's actual UTC+8 submission timestamp; synthetic 09:19/14:58 submission times and implicit generic-spec fallback are removed. Existing order-level allocation, queue, cutoff and causality checks remain. | Verified SSE/SZSE/BSE holiday/session calendar and effective-dated security-type/ETF-specific rule feed are absent; candidate-grade auction-accurate backtests remain blocked without them. | BLOCKED |

## Safety and interpretation

- Signed provenance verification depends on a separately configured verifier and provider allowlist. It does not prove that the provider's underlying source is complete or correct.
- Discovery fetches metadata only. It never downloads or executes repository code. Unknown/restricted licenses remain blocked by the existing license policy.
- Discovery is not strategy approval. Human admission remains separate; no discovery result receives order authority.
- Dividend entitlements are economic income on ex-date; cash is spendable only on payable date. Total-return realized P&L and price-only realized P&L are distinct metrics and must not be added together.
- The generic auction session template is not an official holiday calendar. Missing session coverage or instrument applicability remains fail-closed.
- PAPER-only and live_permission=false restrictions remain in force.

## Exact-commit verification

The prior consolidated commit passed 1,334 backend tests, compileall, dependency
consistency, pip-audit, static audit, mobile cache tests and Cloudflare backend
validation. This follow-up wires the signed scan into the full-market entry and
must receive a fresh full acceptance run on its own exact commit before it is
accepted. The demo-video workflow is tracked separately.

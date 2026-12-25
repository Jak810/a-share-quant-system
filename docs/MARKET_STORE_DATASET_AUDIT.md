# Market-store dataset audit

The research data audit is deliberately fail-closed. It does not infer trading
sessions from weekdays or natural-day gaps.

## API

`SQLiteMarketStore.audit_dataset(...)` loads one explicit
`(source, adjustment_basis)` snapshot and calls `audit_market_bars`.

The caller must supply `expected_observations`, a collection of unique
`(security_code, session_date)` pairs. Build this panel from an independently
verified exchange calendar and point-in-time security listing/delisting
intervals. Do not generate it from the observed bars: doing so would make
missing-session detection circular.

The audit computes:

- SHA-256 of the canonical, ordered market-bar snapshot (same canonical form
  used by the research-runner snapshot binding);
- observed row count and duplicate security/timestamp count;
- missing expected observations, with the ratio denominator equal to the
  expected panel size;
- invalid/unexpected observations and input timestamp regressions;
- coverage of securities represented in the expected panel.

The resulting `DatasetQualityEvidence` can be passed as
`quality_evidence` to `run_sma_parameter_grid_from_store`. The runner checks
that the evidence digest and observed row count bind to the exact snapshot
before running experiments.

## External evidence is not self-certified

The following inputs remain explicit external attestations and must not be
set to true merely to make a dataset pass:

- `trading_calendar_verified`: independent verification of the expected
  exchange sessions;
- `source_lineage_verified`: provider identity, retrieval lineage and
  completeness evidence;
- `corporate_actions_point_in_time`: point-in-time corporate-action and
  adjustment evidence;
- `future_available_at_count`: leakage count from availability-time
  validation.

The audit helper validates and records these declarations; it does not
cryptographically authenticate their issuer or prove their truth. Until
independent evidence exists, set the relevant booleans to false and research
admission remains blocked.

## Important scope limits

This is a local research-data quality check, not a vendor certification,
survivorship-free universe proof, production market-data service, or evidence
that any strategy is profitable. The expected panel is only as trustworthy as
the independently sourced calendar and security lifecycle data used to build
it. Suspended securities should normally have an expected daily observation
when the exchange session is open; the provider must represent the suspension
explicitly rather than silently omitting the bar.

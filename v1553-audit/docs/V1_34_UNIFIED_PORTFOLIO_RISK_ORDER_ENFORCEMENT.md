# V1.34 - Unified portfolio risk enforced at order reservation

## Scope

V1.34 wires the V1.33 bottom-up portfolio risk assessment into the only public
snapshot-controlled paper order/reservation coordinator. The risk evidence is
part of the signed/canonical `PortfolioSnapshot` payload; it is not accepted as
an independent caller-supplied PASS flag.

## Enforcement

- `PortfolioSnapshot` now carries `PortfolioRiskInputs`: current holdings,
  ETF component snapshots, security sector/theme metadata, liquidity evidence,
  pairwise correlations, assessment date and explicit limits.
- Canonical snapshot SHA-256 includes all of those fields. The injected source
  verifier must authenticate this complete canonical payload in production.
- Current underlying holdings must exactly reconcile by code and market value
  to the account position snapshot (`quantity * market_price`). Duplicate or
  missing position rows fail closed.
- The coordinator projects the order into the portfolio before reserving:
  BUY adds proposed market value; SELL removes only the independently attested
  position value and cannot exceed the attested quantity/sellable quantity.
- The projected portfolio is passed through ETF look-through, sector/theme,
  correlation-cluster and liquidity checks. A new ETF without component data,
  a new stock without classification/liquidity data, incomplete correlations,
  stale evidence or a breached limit blocks the order.
- The projected risk evidence digest is included in the request digest and
  immutable `controlled_order_evidence` audit row.
- After `BEGIN IMMEDIATE`, the coordinator rechecks snapshot freshness and source
  attestation, recalculates the canonical snapshot hash, reruns the projected
  portfolio gate, and repeats central stop-risk revaluation. Any evidence or
  calculation drift aborts the transaction before reservation/order writes.
- A fully exited portfolio is represented as a valid zero-invested exposure
  book; this does not mean the account has zero cash or zero financial risk.

## Important boundaries

- This remains a single-host SQLite paper/reference implementation. No broker
  adapter, live orders, production key custody, production source identity,
  distributed transaction, HA, or disaster-recovery guarantee is provided.
- The included test verifier is deliberately not production authentication.
  A production verifier must authenticate source identity and signature over
  the canonical snapshot, including `PortfolioRiskInputs`.
- Market value reconciliation assumes the account snapshot's position mark and
  the risk exposure book use the same valuation basis and timestamp. Production
  feeds must define corporate-action, accrued cash, FX and settlement semantics.
- Correlation clusters remain a concentration proxy, not a full covariance,
  VaR, ES, stress-loss or tail-dependence model. Liquidity exit days are a
  simplified ADV/participation estimate, not order-book market impact.
- Current default limits are illustrative configuration values, not approved
  investment policy values. They must be loaded from the governed policy and
  parameter approval process before any production use.
- The risk assessment is mandatory for paper order creation through this
  coordinator; this does not prove every application deployment exposes only
  this coordinator. API/service boundary and deployment review remain required.

## Verification

See `V1_34_TEST_REPORT.md` for the exact full-suite, strict warning, compile and
archive-integrity results.

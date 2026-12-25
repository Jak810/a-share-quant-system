# V1.31 - Fill-stage account snapshot attestation

## Scope

V1.31 strengthens the paper fill write boundary. `UnifiedFillCoordinator.post_fill()` now requires a distinct fill-stage `PortfolioSnapshot` and an injected verifier. It does not silently reuse the order-creation snapshot.

## Enforced checks

- Missing verifier or missing snapshot fails closed.
- Snapshot account identity, source ID, nonce, finite observation timestamp, canonical content SHA-256 and freshness are checked.
- The verifier is called before risk calculation and again after acquiring the SQLite `BEGIN IMMEDIATE` write lock.
- Risk-engine positions and account equity must exactly match the supplied attested snapshot.
- The snapshot account must match the order account.
- A `(account_id, nonce)` can be consumed only once; nonce consumption, fill accounting, order update, budget transfer, append-only events and unified commit are written in the same transaction.
- Snapshot evidence is persisted with source ID, observation time, content hash and fill ID; update/delete triggers make it immutable.
- The snapshot digest and nonce are included in the fill idempotency payload.

## Important limitations

- The verifier is an integration contract. The test verifier accepts a fixed test signature and is **not** production authentication. Production must use an independently managed identity/trust root, signed source payloads, protected key custody, anti-replay controls and audited source onboarding.
- The snapshot is a fill-stage risk input, not proof that the broker's post-trade position/cash report has been independently reconciled. The current risk model still projects the supplied positions through the fill; production integration must define and verify exact snapshot timing/semantics to avoid double-counting fills.
- The existing risk model does not yet provide full ETF component look-through, industry/theme aggregation, robust correlation, liquidity/market-impact or tail-risk controls.
- SQLite is still a single-host paper/reference implementation. This is not distributed atomicity, HA, broker connectivity, live order authorization or production readiness.

## Verification

Run:

```bash
PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests
python -m compileall -q backend
```

The V1.31 build report records the actual run results.

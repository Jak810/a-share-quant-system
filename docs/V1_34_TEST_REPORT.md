# V1.34 Test Report

- Full unit suite: 422 passed, 0 failed (strict ResourceWarning mode).
- ResourceWarning promoted to errors: passed.
- `python -m compileall -q backend`: passed.
- ZIP integrity: passed after archive creation and CRC verification.

Focused coverage added in V1.34:

- Missing signed portfolio risk evidence fails closed.
- Position market values must reconcile to look-through holdings.
- Sector concentration breach blocks order reservation.
- Projected BUY exposure is evaluated and can block a previously acceptable
  current portfolio.
- Full SELL exit can result in a valid zero-invested exposure book.
- Portfolio evidence digest is persisted in immutable order audit evidence.
- Mutation of nested evidence while waiting for the transaction is detected
  under the SQLite write lock and leaves no reservation.

# V1.30 Test Report

Executed from the V1.29 baseline after V1.30 changes:

```text
PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests
Ran 393 tests in 8.022s
OK
```

Coverage added/updated includes public legacy budget-reserve closure, public legacy order-create closure, legacy `CentralRiskService.assess_and_reserve()` closure, non-finite snapshot timestamp rejection, and snapshot expiry while waiting for the SQLite write transaction.

`python -m compileall -q backend` and ZIP integrity checks are executed as release gates. These tests establish behavior of the local paper/reference implementation only; they do not establish production identity, source authenticity, independent broker reconciliation, HA/distributed transaction safety, or live-trading readiness.

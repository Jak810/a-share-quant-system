# V1.55.3 Engineering Candidate Acceptance Record

- Record date: 2026-12-23
- Candidate branch: `release/v1.55.3`
- Verified candidate commit: `855bbd8405b8fb4e23d0e248df78b2e5f4a3c644`
- Pull request: [#2 — V1.55.3 engineering package — review only](https://github.com/Jak810/a-share-quant-system/pull/2)
- Decision: **READY FOR ENGINEERING REVIEW; NOT PRODUCTION-ACCEPTED**

This record supersedes older delivery summaries where their commit, test count, repository-import status, or CI status differs. It records evidence observed for the exact candidate commit above. It does not turn external or production blockers into completed work.

## 1. Candidate acceptance scope

The engineering candidate is intended for source review, reproducible backend regression testing, research/backtest development, and PAPER/reference-flow evaluation. Its scope is the previously approved first-stage universe of ordinary A-shares listed in Shanghai, Shenzhen and Beijing, plus ETFs.

The candidate is not an exchange-connected or broker-connected production trading release. Research discovery, algorithm implementation, evaluation, ranking and candidate preparation remain separated from human approval and execution authorization. Research components do not receive production trading credentials or order-write permissions.

## 2. Verified cloud build evidence

Both GitHub Actions runs below completed successfully against the exact same head commit:

| Check | Run | Result | Commit |
|---|---:|---|---|
| Push/archive validation | [#287](https://github.com/Jak810/a-share-quant-system/actions/runs/51249118695) | SUCCESS | `855bbd8405b8` |
| Pull-request/archive validation | [#288](https://github.com/Jak810/a-share-quant-system/actions/runs/51249128146) | SUCCESS | `855bbd8405b8` |

Run #287 job evidence:
- Complete backend test suite: **647 tests, 0 failures, 0 errors** (`Ran 647 tests in 12.549s`, `OK`).
- Python source compilation: passed (`python -m compileall -q backend`).
- Production wheel build: passed.
- Wheel content check: passed; no `tests/` or `unsafe_builders` test-only helpers included.
- ZIP archive integrity and SHA-256 check: passed.
- Safe extraction/path validation and restoration of the reviewed tracked source tree: passed.
- Run #288 independently completed the same workflow successfully on the same commit.

Reproduction command (run from `v1553-audit/`):
```bash
PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests -v
python -m compileall -q backend
python -m pip wheel . --no-deps --wheel-dir dist
```

## 3. Build and archive provenance

The workflow verified the tracked baseline archive:
- File: `a-share-quant-system-v1.55.3-final-engineering.zip`
- Entries: 280
- SHA-256: `3ccc40476209b9c6c376ba6043bb738abf9180dc2d71aa3a3fb6433999736857`

Important provenance boundary: the workflow validates this immutable ZIP, then restores the complete reviewed `v1553-audit/` source tree from the checked-out Git commit before running tests and building the wheel. Therefore the ZIP checksum is evidence for the baseline archive only; it must not be presented as a checksum of the entire current branch snapshot.

The CI-built wheel:
- Filename: `qiyun_a_share_quant-1.55.3-py3-none-any.whl`
- Size: 184,361 bytes
- SHA-256: `4ff14195dbb6d8e6e93d1271cf267996d9975f40f331bd8f23bf5530df0d65c1`

The workflow built and inspected this wheel, but did not publish it as a downloadable GitHub release asset. The exact candidate source snapshot is available from the branch archive:
[Download the release/v1.55.3 source snapshot](https://github.com/Jak810/a-share-quant-system/archive/refs/heads/release/v1.55.3.zip)

## 4. Engineering changes included in this candidate

The exact head includes, among other previously implemented modules and controls:
- Centralized risk budget, portfolio exposure and ETF look-through reference logic, with fail-closed entry points and PAPER-only admission boundaries.
- Order lifecycle, cancel/terminal-report handling, fill evidence binding, nonce/replay protection, and atomic local ledger posting.
- Cross-stream sequence fencing and regression coverage for selected fill/cancel/terminal-report races.
- UNKNOWN-order containment, reservation freeze, account reconciliation lock, out-of-band runbook, and a disabled reconciliation-only importer scaffold.
- Reconciliation trust-boundary contracts: independent account/source authorization interface, signature/evidence verification interfaces, durable one-time nonce reference adapter, and content-addressed immutable SQLite evidence archive reference adapter.
- Selected multi-process races and SQLite process-crash rollback/reopen tests.
- Global algorithm discovery/research governance, license gates, walk-forward/multiple-testing diagnostics, news/event registry and deterministic multi-role review foundations.
- Production infrastructure readiness specification for identity/keys, database HA/DR, operations/monitoring and Mainland deployment.

These are engineering capabilities and reference implementations at the stated scope. They are not claims of production-grade trust roots, complete global data coverage, production LLM autonomy, broker reconciliation or multi-host consensus.

## 5. Release-blocking items that remain OPEN / EXTERNAL / BLOCKED

| Area | Current status | Required before production acceptance |
|---|---|---|
| G-001/G-002 | BLOCKED | Broker-authenticated terminal reports, authoritative UNKNOWN resolution, separately authorized reconciliation-only importer, full-account reconciliation and dual-control unlock |
| G-003 | PARTIAL | Full state-permutation coverage, broker replay under real event streams, production DB and multi-host fencing/partition/crash acceptance |
| G-004 | EXTERNAL/BLOCKED | Selected broker API agreement, sandbox validation, account permissions, production credentials and separate user authorization |
| G-005–G-008 | PARTIAL/EXTERNAL | Official/authorized security master, point-in-time trading rules, licensed multi-source market data and historical ETF constituent look-through |
| G-009 | PARTIAL | Full A-share/ETF point-in-time data, transaction cost/capacity/slippage calibration, out-of-sample and portfolio end-to-end validation |
| G-010–G-012 | PARTIAL/EXTERNAL | Isolated research execution, independent statistical/multiple-testing validation, licensed global news feeds, governed LLM runtime, red-team and production monitoring |
| G-013–G-016 | OPEN/EXTERNAL | Production IdP/MFA/RBAC, KMS/HSM, HA database, encrypted offsite backup/DR drills, monitoring/on-call, Mainland infrastructure and compliance approval |
| G-017–G-020 | PARTIAL/OPEN | Authenticated release approval, true-data shadow run, cloud cost telemetry/quotas and independent system acceptance |
| G-021 | CLOSED at current wheel-check scope | Keep wheel-content exclusion check in every release CI |
| G-022 | Legacy unsafe release entry points remain fail-closed | Any future release of committed risk must use independently authenticated reduction/close evidence and atomic unified ledger updates |
| G-023/G-024 | PAPER/reference implementation only | Production identity and key custody, authenticated broker source registry/signatures, full integration and multi-node acceptance |

The reconciliation-only importer remains disabled and non-operational. SQLite nonce/evidence adapters are single-host reference implementations, not KMS/HSM, WORM/object-lock, production identity, or distributed consensus. The process-crash test proves recovery of a local SQLite transaction after process termination, not host-loss or network-partition safety.

## 6. Operational and safety boundaries

- No real broker credentials have been installed or used.
- No live broker connection or real order has been created or submitted.
- No production cloud, Mainland VPC, KMS/HSM, production database, monitoring tenant or DR site is provisioned by this candidate.
- No licensed production market/news data source or independent third-party acceptance is claimed.
- Development, test, PAPER and production environments must remain separated.
- A passing CI run proves the tested repository behavior on the CI runner; it does not prove strategy profitability, live data correctness, broker authenticity, regulatory compliance, or production resilience.
- Existing provisional thresholds (including daily loss and maximum drawdown settings) must not be silently represented as final approved live parameters. The formal risk policy and parameter approval process remains authoritative.

## 7. Candidate decision and next gates

**Engineering candidate decision: PASS FOR REVIEW, WITH EXPLICIT EXTERNAL GATES.**

This means the exact Git head has two successful cloud validation runs, the complete backend suite passes, the production wheel builds, and test-only helpers are excluded. It does not mean independent code review, complete system acceptance, operational deployment or live-trading authorization has occurred.

Remaining candidate-release housekeeping:
1. Review this record and the PR diff against the exact head SHA.
2. Obtain independent engineering/security review and record accepted findings.
3. If a downloadable wheel is required, publish the verified wheel as a release artifact with its checksum; the current workflow does not publish it.
4. Keep the PR open and draft until review is complete. Do not merge or deploy solely because CI is green.

Production release remains separately blocked by the external and system acceptance gates in Section 5.


## 8. Subsequent integration-boundary test increment (2026-12-23)

The earlier 647-test result above is retained as historical evidence for commit `855bbd8405b8`. Subsequent changes added two regression tests in `backend/tests/test_integration.py`:
- MANUAL_LIVE must remain BLOCKED unless the risk policy is fully approved and a trusted central-risk result is supplied.
- The integrated review is advisory only: it must not create an order or broker authorization.

The code/test commit `a6c234050f844ffac74102eb33657c0a1dc05443` was validated by both Actions #291 and #292, each SUCCESS. Run #292 log records **649 tests, 0 failures, 0 errors** (`Ran 649 tests in 7.246s`, `OK`), followed by successful compileall, wheel build and test-only helper exclusion scan (63 wheel entries). The subsequent documentation-only commits `aa395e6c5a64` and later must still be judged by their own Actions results; do not transfer a prior SHA's CI status to a later commit.

This incremental test work strengthens the fail-closed integration boundary. It does not complete end-to-end market-data-to-paper-order integration, does not restore the disabled legacy central-risk result path, and does not close the external G-001–G-020/G-023/G-024 gates.

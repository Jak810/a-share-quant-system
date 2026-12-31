# PR #34 release-candidate review artifacts

This temporary branch exists only for independent review of the PR #34 release candidate. It is **not to be merged**.

It contains no application source code and no `.github/workflows`.

The previous commit `c6a1a3885d540bc3abef05570a89d2161a3975f7` is **superseded**. Use this later commit on `review/pr34-rc-f1-f8`.

## Purpose

Independent reviewers can read the patch, the consolidated report, and the local test logs in a browser without uploading attachments.

- Pull request: https://github.com/Jak810/a-share-quant-system/pull/34
- PR branch (unchanged by this review branch): `cursor/remaining-roadmap-delivery-b42a`
- Base commit (PR #34 head): `77bdba5abe04376160d40b4980ed172e285eb48f`
- Patch SHA-256: `24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69`

## Authoritative evidence

The single authoritative local evidence file is `pr34-release-candidate/logs/FINAL_ACCEPTANCE.log`.

- Result: **OVERALL PASS**
- Local run: 2026-12-31 12:37–12:40 +0800
- Base commit: `77bdba5abe04376160d40b4980ed172e285eb48f`
- Resulting local commit after `git am` on that base: `1a123a3cf16667d02f0f53b25c8059aef9ba6148`
- Runner: `pr34-release-candidate/run_final_acceptance.sh`

`pr34-release-candidate/logs/superseded/` holds earlier runs, including the failed combined `patched-ci.log`. The root cause of that failed run is recorded in `pr34-release-candidate/logs/superseded/README.md`. Those files are not final evidence.

Verify the package hashes from the package directory:

```bash
cd pr34-release-candidate && sha256sum -c SHA256SUMS
```

The uploaded checksum manifest used `./release-candidate/` path prefixes from the tarball root. The published `SHA256SUMS` keeps the same SHA-256 values and lists paths relative to `pr34-release-candidate/`.

## Evidence limits

- GitHub Actions on the patched code: **NOT RUN**
- iPhone Safari / Home Screen: **NOT VERIFIED**
- Production: **NOT VERIFIED**

## How to reproduce

Do **not** apply this patch on PR #34 unless the owner separately approves that step. For an independent local check against the recorded base commit:

```bash
git fetch origin && git checkout 77bdba5abe04376160d40b4980ed172e285eb48f && curl -sLO https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/0001-pr34-release-blockers-f1-f8.patch && sha256sum 0001-pr34-release-blockers-f1-f8.patch && git apply --check 0001-pr34-release-blockers-f1-f8.patch && git am --3way 0001-pr34-release-blockers-f1-f8.patch
```

Expected `sha256sum` output:

```
24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69  0001-pr34-release-blockers-f1-f8.patch
```

To pin the download to an exact commit, replace `review/pr34-rc-f1-f8` in the raw URL with that commit SHA.

## How to rerun the final local acceptance

`run_final_acceptance.sh` clones the public repository into a temporary directory, checks out `77bdba5abe04376160d40b4980ed172e285eb48f`, asserts the patch SHA-256, applies the patch, and rewrites `logs/FINAL_ACCEPTANCE.log`. It does not push, merge, or deploy.

The published script expects the package at `/workspace/qiyun-release/release-candidate`. After downloading this review package:

```bash
mkdir -p /workspace/qiyun-release
# from a checkout of this review branch:
cp -a pr34-release-candidate /workspace/qiyun-release/release-candidate
bash /workspace/qiyun-release/release-candidate/run_final_acceptance.sh
```

A later rerun can produce a different local commit SHA because `git am` records a new commit timestamp. The patch SHA-256 must stay `24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69`.

## Files

Branch: https://github.com/Jak810/a-share-quant-system/tree/review/pr34-rc-f1-f8

Replace `review/pr34-rc-f1-f8` with the commit SHA to pin any URL below.

### `.gitattributes`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/.gitattributes
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/.gitattributes

### `README.md`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/README.md
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/README.md

### `pr34-release-candidate/0001-pr34-release-blockers-f1-f8.patch`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/0001-pr34-release-blockers-f1-f8.patch
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/0001-pr34-release-blockers-f1-f8.patch

### `pr34-release-candidate/PR34_RELEASE_CANDIDATE_REPORT.md`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/PR34_RELEASE_CANDIDATE_REPORT.md
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/PR34_RELEASE_CANDIDATE_REPORT.md

### `pr34-release-candidate/patch.sha256`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/patch.sha256
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/patch.sha256

### `pr34-release-candidate/SHA256SUMS`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/SHA256SUMS
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/SHA256SUMS

### `pr34-release-candidate/run_final_acceptance.sh`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/run_final_acceptance.sh
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/run_final_acceptance.sh

### `pr34-release-candidate/logs/FINAL_ACCEPTANCE.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/FINAL_ACCEPTANCE.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/FINAL_ACCEPTANCE.log

### `pr34-release-candidate/logs/superseded/`

- tree: https://github.com/Jak810/a-share-quant-system/tree/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded

### `pr34-release-candidate/logs/superseded/README.md`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/README.md
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/README.md

### `pr34-release-candidate/logs/superseded/baseline-ci.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/baseline-ci.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/baseline-ci.log

### `pr34-release-candidate/logs/superseded/baseline-extra.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/baseline-extra.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/baseline-extra.log

### `pr34-release-candidate/logs/superseded/baseline-unittest.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/baseline-unittest.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/baseline-unittest.log

### `pr34-release-candidate/logs/superseded/files-added.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/files-added.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/files-added.txt

### `pr34-release-candidate/logs/superseded/files-removed.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/files-removed.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/files-removed.txt

### `pr34-release-candidate/logs/superseded/fresh-patched-unittest.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/fresh-patched-unittest.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/fresh-patched-unittest.log

### `pr34-release-candidate/logs/superseded/mobile-ui-tests.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/mobile-ui-tests.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/mobile-ui-tests.log

### `pr34-release-candidate/logs/superseded/paper-safety-grep.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/paper-safety-grep.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/paper-safety-grep.txt

### `pr34-release-candidate/logs/superseded/patch-diffstat.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patch-diffstat.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patch-diffstat.txt

### `pr34-release-candidate/logs/superseded/patched-ci.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patched-ci.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patched-ci.log

### `pr34-release-candidate/logs/superseded/patched-extra.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patched-extra.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patched-extra.log

### `pr34-release-candidate/logs/superseded/patched-unittest.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patched-unittest.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/patched-unittest.log

### `pr34-release-candidate/logs/superseded/safety-gate.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/safety-gate.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/safety-gate.log

### `pr34-release-candidate/logs/superseded/sw-30x-repeat.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/sw-30x-repeat.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/sw-30x-repeat.log

### `pr34-release-candidate/logs/superseded/sw-tests.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/sw-tests.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/sw-tests.log

### `pr34-release-candidate/logs/superseded/worker-tests.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/worker-tests.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/superseded/worker-tests.log

## Chromium 147 offline-test fix (proposed, test-only)

This section publishes a proposed test-only fix for the Chromium 147 offline service-worker assertion. It is evidence for review. It is not applied to PR #34 by this branch.

- Base PR #34 head: `83e4e755a3657b7435f4e546478defa1611b3b39`
- Patch SHA-256: `955a51818ed667b25362ef89f85eab76f209b4ed5df5983f02be8bca05a775e9`
- Changes only `tests/mobile_pwa/service-worker.test.cjs`
- `mobile/sw.js` unchanged
- Results are **LOCAL runs**
- GitHub Actions on this fix: **not yet run**
- iPhone Safari: **NOT VERIFIED**

Verify the package hashes:

```bash
cd offline-fix && sha256sum -c SHA256SUMS
```

### Report and patch

- report blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/REPORT.md
- report raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/offline-fix/REPORT.md
- patch blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/offline-test.patch
- patch raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/offline-fix/offline-test.patch
- patch.sha256 blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/offline-test.patch.sha256
- SHA256SUMS blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/SHA256SUMS
- proposed patch blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/proposed/offline-test.patch
- logs tree: https://github.com/Jak810/a-share-quant-system/tree/review/pr34-rc-f1-f8/offline-fix/logs

### Logs

- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cache-mode-variants.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp-chrome147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp-chrome157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp-shell147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp2-chrome147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp2-chrome157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp2-shell147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp3-chrome147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp3-chrome157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/cdp3-shell147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/default-chrome157-offline.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/forcecache-chrome157-offline.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/header-modes.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/instrumented-chrome-157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/instrumented-full-chromium-147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/instrumented-headless-shell-147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/nocache-shell147-offline.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/offline-nav-effect.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/offline-order.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-chrome147-sw-clean.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-chrome147-sw.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-chrome147-ui.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-chrome157-sw.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-chrome157-ui.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-chrome157-worker.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-safety.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-shell147-sw.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-shell147-ui.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/proposed-shell147-worker.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/repro-chrome-157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/repro-full-chromium-147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/repro-headless-shell-147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/route-offline-chrome147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/route-offline-chrome157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/route-offline-full-chrome147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/route-offline-full-chrome157.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/route-offline-full-shell147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/route-offline-shell147.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/server-down.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/sw-lifecycle.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/ui-chrome147-baseline-repeat.log
- https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/offline-fix/logs/ui-chrome147-proposed-repeat.log

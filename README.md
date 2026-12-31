# PR #34 release-candidate review artifacts

This temporary branch exists only for independent review of the PR #34 release candidate. It is **not to be merged**.

It contains no application source code and no `.github/workflows`. The files under `pr34-release-candidate/` are the uploaded review package, committed byte-for-byte unchanged.

## Purpose

Independent reviewers can read the patch, the consolidated report, and the local test logs in a browser without uploading attachments.

- Pull request: https://github.com/Jak810/a-share-quant-system/pull/34
- PR branch (unchanged by this review branch): `cursor/remaining-roadmap-delivery-b42a`
- Base commit (PR #34 head): `77bdba5abe04376160d40b4980ed172e285eb48f`
- Patch SHA-256: `24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69`

## Evidence limits

- All test results in this package are **LOCAL runs**, not GitHub Actions.
- GitHub Actions on the patched code has **not** run, because nothing was pushed to PR #34.
- iPhone Safari compatibility is **unverified**.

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

### `pr34-release-candidate/logs/baseline-ci.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/baseline-ci.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/baseline-ci.log

### `pr34-release-candidate/logs/baseline-extra.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/baseline-extra.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/baseline-extra.log

### `pr34-release-candidate/logs/baseline-unittest.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/baseline-unittest.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/baseline-unittest.log

### `pr34-release-candidate/logs/files-added.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/files-added.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/files-added.txt

### `pr34-release-candidate/logs/files-removed.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/files-removed.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/files-removed.txt

### `pr34-release-candidate/logs/fresh-patched-unittest.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/fresh-patched-unittest.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/fresh-patched-unittest.log

### `pr34-release-candidate/logs/mobile-ui-tests.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/mobile-ui-tests.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/mobile-ui-tests.log

### `pr34-release-candidate/logs/paper-safety-grep.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/paper-safety-grep.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/paper-safety-grep.txt

### `pr34-release-candidate/logs/patch-diffstat.txt`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patch-diffstat.txt
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patch-diffstat.txt

### `pr34-release-candidate/logs/patched-ci.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patched-ci.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patched-ci.log

### `pr34-release-candidate/logs/patched-extra.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patched-extra.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patched-extra.log

### `pr34-release-candidate/logs/patched-unittest.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patched-unittest.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/patched-unittest.log

### `pr34-release-candidate/logs/safety-gate.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/safety-gate.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/safety-gate.log

### `pr34-release-candidate/logs/sw-30x-repeat.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/sw-30x-repeat.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/sw-30x-repeat.log

### `pr34-release-candidate/logs/sw-tests.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/sw-tests.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/sw-tests.log

### `pr34-release-candidate/logs/worker-tests.log`

- blob: https://github.com/Jak810/a-share-quant-system/blob/review/pr34-rc-f1-f8/pr34-release-candidate/logs/worker-tests.log
- raw: https://raw.githubusercontent.com/Jak810/a-share-quant-system/review/pr34-rc-f1-f8/pr34-release-candidate/logs/worker-tests.log

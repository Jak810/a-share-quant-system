# Superseded local logs

These files are retained for transparency. They are **not** the final acceptance evidence.

The final local acceptance evidence is `../FINAL_ACCEPTANCE.log`, produced by `../../run_final_acceptance.sh` on 2026-12-31 starting 12:37:42 Asia/Shanghai. That run used patch SHA-256 `24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69` and produced local commit `1a123a3cf16667d02f0f53b25c8059aef9ba6148`.

Times below are file modification times in Asia/Shanghai (UTC+8).

| File | What it was | Why superseded |
|---|---|---|
| `patched-ci.log` | Earlier combined patched run, written 2026-12-31 11:29:04. It recorded `static_audit_exit=1`, `safety_gate_exit=1`, `scripts_pycompile_exit=1`, `cf_mobile_exit=1`, and `worker_tests_exit=1`. | **Earlier failed combined run.** Two different causes, both later corrected before the final patch was frozen. (1) Runner quoting bugs: the static-audit step used inline `python -c` whose escaped quotes were stripped, so Python 3.11 saw `totals["lines"]` inside a double-quoted f-string and raised `SyntaxError: f-string: unmatched '['`. The Cloudflare/mobile inline-script step similarly lost the newline escape and raised `SyntaxError: unterminated string literal`. The same unterminated-string error appears in `baseline-ci.log`, which is the unpatched tree, so that error is not a patch defect. (2) Real intermediate defects that were fixed before the patch was written: `scripts/check_mobile_paper_safety.py` then contained a broken regex quote (`r'["']?...`), causing the safety-gate and `py_compile` SyntaxErrors; `tests/mobile_pwa/worker.test.cjs` then called `execFileSync` against an in-process HTTP server, which blocked the event loop until the run was interrupted (`worker_tests_exit=1`, cancelled after about 509 seconds). The frozen patch contains the corrected safety script (triple-quoted regex) and the async `execFile` worker test. Those later fixes are confirmed by `FINAL_ACCEPTANCE.log`, not by these earlier files. |
| `baseline-ci.log` | Baseline `77bdba5` combined run, 11:07:26. pip check, pip-audit, 1294 unittests, and compileall passed; the Cloudflare/mobile inline check failed with the same runner quoting bug (`unterminated string literal`). | Superseded baseline attempt. Not used as final evidence. |
| `baseline-unittest.log` | Full baseline unittest output, 11:07:26, 1294 tests OK. | Earlier baseline run. Final patched unittest result is in `FINAL_ACCEPTANCE.log`. |
| `patched-unittest.log` | Full patched unittest output, 11:20:21, 1294 tests OK. | Earlier patched run, before the clean final sequence. |
| `baseline-extra.log` | Later helper-file rerun of static audit, Cloudflare/D1 validation, and PWA build on the baseline, 11:29:28. | Separate later log. Superseded by the final sequence. |
| `patched-extra.log` | Later helper-file rerun of the same checks on the patched tree, 11:29:29. | Separate later log. Superseded by the final sequence. |
| `safety-gate.log` | Later PAPER safety-gate pass, 11:28:51. | Separate later log. Superseded by the final sequence. |
| `worker-tests.log` | Later worker test pass, 5/5, 11:28:52, after the deadlock fix. | Separate later log. Superseded by the final sequence. |
| `mobile-ui-tests.log` | Mobile UI tests, 4/4, 11:28:53. | Earlier separate log. Superseded by the final sequence. |
| `sw-tests.log` | Service-worker tests, 9/9, 11:29:06. | Earlier separate log. Superseded by the final sequence. |
| `sw-30x-repeat.log` | 30 consecutive service-worker suite passes, 11:36:03. | Earlier flake soak. The final sequence repeats the suite 10 times inside `FINAL_ACCEPTANCE.log`. |
| `fresh-patched-unittest.log` | Unittest output from the earlier fresh-apply verification, 11:36:45, 1294 tests OK. | Earlier apply check. The final sequence repeats apply and unittest from a fresh clone. |
| `patch-diffstat.txt` | Diffstat from the earlier fresh apply, 11:36:30. | Earlier record. The final sequence records the diffstat again. |
| `files-added.txt` | Added-file list from the earlier fresh apply, 11:36:30. | Earlier record. |
| `files-removed.txt` | Removed-file list from the earlier fresh apply, empty, 11:36:30. | Earlier record. |
| `paper-safety-grep.txt` | Grep of `live_permission` and related strings, 11:37:00. | Earlier supporting grep, not part of the final acceptance sequence. |

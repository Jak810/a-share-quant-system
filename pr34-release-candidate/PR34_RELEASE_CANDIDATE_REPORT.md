# PR #34 Consolidated Release Candidate Report (F1–F8)

- **Generated:** 2026-12-31 (Asia/Shanghai, UTC+8)
- **Repository:** `https://github.com/Jak810/a-share-quant-system`
- **Base commit (PR #34 head):** `77bdba5abe04376160d40b4980ed172e285eb48f` (branch `cursor/remaining-roadmap-delivery-b42a`, base `main` at `c9d6ae3bf10cf46eda7deeba8a8bb9bc7550d8e7`)
- **Remote status:** **PR #34 is open and unmerged at `77bdba5abe04376160d40b4980ed172e285eb48f`. Nothing has been pushed, committed remotely, merged, deployed, or changed on GitHub.**
- **F4 Owner Decision Applied:** Mobile approvals endpoint (`/api/approvals`) and UI are **temporarily disabled** for this release.
- **Trading Safety:** System remains **PAPER-only** with `live_permission: false` everywhere. No broker connectivity, real-money trading, short selling, options, or live-trading permissions are enabled.

---

## 1. Patch Artifact & Clean-Apply Verification

- **Single consolidated patch:** `/workspace/qiyun-release/release-candidate/0001-pr34-release-blockers-f1-f8.patch`
- **SHA-256:** `24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69` (also recorded in `/workspace/qiyun-release/release-candidate/patch.sha256`)
- **Diffstat:** `19 files changed, 1781 insertions(+), 70 deletions(-)`
  - **Existing PR files removed:** `0` (verified via `comm -23` on `git ls-files` before vs after)
  - **Existing PR files modified:** `8`
  - **New files added:** `11`
- **Fresh checkout verification (on a clean detached clone of `77bdba5abe04376160d40b4980ed172e285eb48f`):**
  - `git apply --check /workspace/qiyun-release/release-candidate/0001-pr34-release-blockers-f1-f8.patch` → **OK (exit 0)**
  - `git am --3way /workspace/qiyun-release/release-candidate/0001-pr34-release-blockers-f1-f8.patch` → **OK (exit 0)**

---

## 2. Summary of Code Changes (by Blocker & File)

| Blocker | File(s) | Summary of Change |
|---|---|---|
| **F1** (Manual PWA deploy + backend precheck + SW gate) | `.github/workflows/deploy-mobile-pwa.yml` | Keeps `build` and `cache-tests` on PR/push/dispatch. Restricts `deploy` strictly to `workflow_dispatch` on `main` with `inputs.confirm_deploy == 'yes'` and `needs: [build, cache-tests]`. Adds pre-deploy verification of production Worker `/health` (`ok: true`, `mode: "paper-read-only"`, `live_permission: false`, `approvals_enabled: false`, required endpoints present) plus unauthenticated 401/403 origin checks before `actions/deploy-pages@v4`. |
| **F2** (Mobile login resilience) | `mobile/index.html` | Moves `loadControlPanels()` out of the login `try` block. Fetches each panel (`/api/positions`, `/api/orders`, `/api/alerts`, `/api/reports`) in an independent `try/catch` (`loadPanel`). Panel failures show a visible per-panel error (`面板暂不可用：...`) and never log the user out. Logout resets all four panels to their unauthenticated placeholders. |
| **F3** (Deployment order enforcement) | `.github/workflows/deploy-cloudflare-mobile-backend.yml`, `.github/workflows/deploy-mobile-pwa.yml` | Backend deploy remains manual-only (`confirm_deploy == 'yes'`) and adds unauthenticated post-deploy `/health` + 401/403 checks when `vars.QIYUN_MOBILE_API_URL` is configured. Frontend deploy cannot run until the updated backend reports the new endpoints on `/health`. |
| **F4** (Disable mobile approvals) | `cloudflare/worker/src/index.js`, `mobile/index.html`, `docs/TWELVE_AREA_PLATFORM_ACCEPTANCE.md`, `backend/tests/test_governance_ops_security_mobile.py` | Worker `/api/approvals` (all methods after auth) returns **HTTP 403** `{"error":"mobile_approvals_disabled","reason":"...","approvals_enabled":false,"live_permission":false}` and writes nothing to `paper_approvals`. Worker `/health` reports `live_permission: false`, `approvals_enabled: false`, and `endpoints` excluding `/api/approvals`. Mobile UI removes the approval form, inputs, submit button, and `POST /api/approvals` handler, replacing them with a read-only disabled notice (`#approvals-disabled`). Section 12 of `docs/TWELVE_AREA_PLATFORM_ACCEPTANCE.md` updated so it does not claim mobile approvals are enabled or genuine dual approval. |
| **F5** (XSS protection) | `mobile/index.html` | Removes all `.innerHTML` usage in `renderList()`. Builds DOM items exclusively with `document.createElement`, `textContent`, and `replaceChildren`. |
| **F6** (Endpoint verification script) | `scripts/verify_mobile_backend.sh` | Executable owner-run script reading `QIYUN_MOBILE_API_URL` and `QIYUN_MOBILE_PASSWORD` from env vars (never prints password or token). Verifies `/health`, unauthenticated 401/403 origin checks, authenticated `/api/overview`, `/api/positions`, `/api/orders`, `/api/alerts`, `/api/reports`, disabled `GET`/`POST /api/approvals` (403, incl. `enable_live: true`), and logout token invalidation. |
| **F7** (Rollback incl. D1) | `scripts/rollback_mobile_frontend.py`, `PR34_RELEASE_PLAN.md`, this report | Migration `0004_mobile_control.sql` remains additive/forward-only. Pre-deploy Time Travel bookmark + export documented; Worker rollback via `npx wrangler rollback` without dropping tables; frontend rollback script restores non-`sw.js` content while keeping the network-first worker. |
| **F8** (Network-first SW + tests + flake fix) | `mobile/sw.js`, `mobile/index.html`, `scripts/rollback_mobile_frontend.py`, `tests/mobile_pwa/fixtures/legacy/*`, `tests/mobile_pwa/service-worker.test.cjs` | Implements network-first public app shell with offline fallback (`qiyun-mobile-v2`, deletes old `qiyun-mobile-*` caches including `qiyun-mobile-v1` on activate, `skipWaiting()` + `clients.claim()`, never caches `/api/*` or authenticated/`private`/`no-store` responses). Adds visible build marker `mobile-pr34-v2`, `updateViaCache: "none"`, update prompt without forced reload, and 9 Chromium SW tests with the migration flake resolved. |
| **CI Safety Gate & New Tests** | `scripts/check_mobile_paper_safety.py`, `tests/mobile_pwa/worker.test.cjs`, `tests/mobile_pwa/mobile-ui.test.cjs`, `.github/workflows/mobile-pwa-cache-tests.yml`, `.github/workflows/cloudflare-mobile-backend.yml` | Adds automated PAPER-only safety gate (fails on `live_permission: true`, forbidden broker/live/short/options routes, `.innerHTML`, Web Storage, enabled approvals, or legacy `qiyun-mobile-v1`), 5 Worker + `verify_mobile_backend.sh` Node unit tests, and 4 Chromium UI tests (F2/F4/F5), wired into read-only CI workflows. |

---

## 3. Verification Results: Local vs GitHub Actions

### 3.1 Passed Locally on This Computer

All local Python checks ran in a fresh Python **3.11.18** virtual environment installed from the exact `requirements-ci-py311.lock`. All local browser tests ran in **Chromium 157.0.8103.78** via `playwright-core@1.59.1`. Logs are saved under `/workspace/qiyun-release/release-candidate/logs/`.

| Suite / Gate | Command (mirrored from `.github/workflows`) | Baseline `77bdba5` | Patched Release Candidate | Status |
|---|---|---|---|---|
| Dependency consistency | `python -m pip check` | 0 broken (exit 0) | 0 broken (exit 0) | **PASS (local)** |
| Vulnerability audit | `pip-audit --local` | 0 vulnerabilities (exit 0) | 0 vulnerabilities (exit 0) | **PASS (local)** |
| Complete backend unit tests | `PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests -v` | **1,294 passed, 0 failed** (11.888s) | **1,294 passed, 0 failed** (11.593s on fresh apply) | **PASS (local)** |
| Python bytecode compile | `python -m compileall -q backend` | exit 0 | exit 0 | **PASS (local)** |
| Static code audit | `audit.yml` AST/TODO scan on `backend/qiyun` | 116 files, 28,805 lines, 932 funcs, 334 classes, **0 findings** | 116 files, 28,805 lines, 932 funcs, 334 classes, **0 findings** | **PASS (local)** |
| Cloudflare mobile backend validation | `node --check` Worker + inline HTML JS + SQLite D1 migrations | exit 0 (10 tables) | exit 0 (10 tables) | **PASS (local)** |
| Mobile PWA static build check | `deploy-mobile-pwa.yml` static file & manifest validation | exit 0 | exit 0 | **PASS (local)** |
| PAPER-only CI safety gate (new) | `python scripts/check_mobile_paper_safety.py` | N/A (new) | exit 0 | **PASS (local)** |
| Worker + `verify_mobile_backend.sh` unit tests (new) | `node --test tests/mobile_pwa/worker.test.cjs` | N/A (new) | **5 passed, 0 failed** (0.55s) | **PASS (local)** |
| Mobile UI tests — F2, F4, F5 XSS (new) | `node --test tests/mobile_pwa/mobile-ui.test.cjs` | N/A (new) | **4 passed, 0 failed** (1.37s) | **PASS (local)** |
| Service worker tests — F8 (new) | `node --test tests/mobile_pwa/service-worker.test.cjs` | N/A (new) | **9 passed, 0 failed** (12.99s) | **PASS (local)** |
| SW flakiness soak test (new) | 30 consecutive full runs of `service-worker.test.cjs` | N/A | **30/30 suite runs passed (270/270 test cases, 0 failures)** | **PASS (local)** |

### 3.2 GitHub Actions Results

- **GitHub Actions results for this release candidate: NOT AVAILABLE.** Nothing has been pushed to GitHub.
- The existing green GitHub Actions runs on `77bdba5` (full acceptance `52811962899`, static audit `52811962721`, Cloudflare mobile backend validation `52811962714`, mobile PWA build `52811962796`) apply **only** to `77bdba5` and do **not** validate this patch.
- After owner approval to push this patch to PR #34, all workflows (including the new `Mobile PWA cache tests` workflow) must pass on the **exact final commit SHA** before merging.

---

## 4. Rollback-Test Timeout Investigation & Resolution

- **Observed failure (earlier draft):** The `rollback` test in `tests/mobile_pwa/service-worker.test.cjs` intermittently timed out inside `migrate()` with `Timed out: migration to network-first worker` (reproduced locally at **2 failures in 15 runs**, ~13% failure rate).
- **Root cause identified:**
  1. Instrumentation of Chromium's service-worker lifecycle showed that `qiyun-mobile-v2` completed `install` and resolved `self.skipWaiting()`, creating `qiyun-mobile-v2`, yet remained stuck in `waiting: "installed"` while `qiyun-mobile-v1` remained `active: "activated"`.
  2. Immediately after triggering `reg.update()`, `migrate()` entered an `until()` polling loop that called `workerInfo()`, which sent `controller.postMessage({type: "QIYUN_CACHE_INFO"}, [channel.port2])` to the **active legacy worker** (`qiyun-mobile-v1`).
  3. Because the legacy worker has no `message` listener, each call stalled for 1,000ms (its timeout), leaked an unclosed `MessagePort`, and continuously dispatched `ExtendableMessageEvent` traffic into the legacy worker during Chromium's `TryActivate()` window, stalling the transition from `waiting` to `activating`.
- **Fix applied (in `tests/mobile_pwa/service-worker.test.cjs`):**
  1. `migrate()` and the `legacy migration` test now wait for activation to complete (observable via `caches.keys()` showing `qiyun-mobile-v2` present and `qiyun-mobile-v1` deleted) **before** calling `workerInfo()`.
  2. `workerInfo()` now explicitly closes `channel.port1` on both response and timeout.
- **Verification:**
  - Targeted `rollback` test: **25/25 consecutive passes (0 failures)**.
  - Full 9-test `service-worker.test.cjs` suite: **30/30 consecutive runs passed (270/270 test executions, 0 failures)**, log at `/workspace/qiyun-release/release-candidate/logs/sw-30x-repeat.log`.

---

## 5. PAPER-Only & Trading-Safety Confirmations

Verified directly by `scripts/check_mobile_paper_safety.py` (exit 0) and `rg` on the patched files (`/workspace/qiyun-release/release-candidate/logs/paper-safety-grep.txt`):
- `cloudflare/worker/src/index.js`:
  - `/health` returns `mode: "paper-read-only"`, `live_permission: false`, `approvals_enabled: false`.
  - `/api/positions`, `/api/orders`, `/api/alerts`, `/api/reports` all return `live_permission: false`.
  - `/api/approvals` returns HTTP 403 `mobile_approvals_disabled`, `approvals_enabled: false`, `live_permission: false`, and never writes to `paper_approvals`.
  - Zero occurrences of `live_permission: true`, `/api/broker`, `/api/live`, `/api/trade`, `/api/short`, or `/api/options`.
- `mobile/index.html`:
  - Zero occurrences of `innerHTML`, `localStorage`, `sessionStorage`, `id="approve"`, or `/api/approvals`.
- Backend Python suite (`1,294` tests passing):
  - Long-only A-share rules unchanged; no short selling, no options, no live broker connectivity, and `grant_live_permission()` / `enable_live` remain refused.

---

## 6. Complete Real-iPhone Safari & Home Screen Manual Test Procedure

> **IMPORTANT: iPhone compatibility is UNVERIFIED.**
> Chromium tests on Linux do **not** establish iPhone Safari or iOS Home Screen PWA compatibility. This manual procedure must be executed on a **physical iPhone** by the owner (or a designated tester with an iPhone). An emulator, desktop Safari, or responsive Chrome DevTools does not satisfy this gate. **Production frontend deployment is blocked until a passing record is completed and accepted by the owner.**

### Prerequisites
- An isolated **HTTPS staging URL** (requires separate owner approval to set up) serving files at path `/a-share-quant-system/` with `Cache-Control: max-age=600` (matching GitHub Pages). Do not use production credentials on staging.
- Three file sets:
  - **L (Legacy):** `tests/mobile_pwa/fixtures/legacy/` (exact copy of `c9d6ae3:mobile/`, using `qiyun-mobile-v1`, no build marker, no control panels).
  - **V2 (Release Candidate):** `mobile/` from the exact approved PR head (visible build `mobile-pr34-v2`, 4 read-only panels, approvals disabled notice).
  - **R (Rollback):** generated from that exact commit via `python3 scripts/rollback_mobile_frontend.py --to c9d6ae3bf10cf46eda7deeba8a8bb9bc7550d8e7 --version mobile-pr34-rollback-v1` (restored legacy content, **new `sw.js` retained**, visible build `mobile-pr34-rollback-v1`).
- **Strict rule during Steps 2–9:** Do **not** clear Safari history/website data, use Private Browsing, delete/reinstall the Home Screen app, or add cache-busting query strings.

### Step-by-Step Procedure

| Step | Area Covered | Actions on Physical iPhone | Expected Result (Pass Criteria) | Fail Criteria | Evidence to Record |
|---|---|---|---|---|---|
| **0** | Device & artifact baseline | Record tester, date/time (Asia/Shanghai), iPhone model, iOS version (Settings → General → About), Safari/WebKit version (from Mac Web Inspector or UA string, or note "not separately available"), staging URL, commit SHA, and SHA-256 of `index.html` & `sw.js` for L, V2, R. | All metadata recorded before testing starts. | Missing device version or artifact hashes. | Completed metadata table. |
| **1** | **First installation** (clean V2 install on a separate staging path or initial check) | Publish **V2** on a clean origin/path (or after clearing data **before** seeding L in Step 2). Open in Safari, wait until `离线缓存` shows `已启用`. Tap Share → **Add to Home Screen**, launch from Home Screen icon. | Visible build shows `mobile-pr34-v2`; `已启用` shown in both Safari and Home Screen app; approvals section shows `已关闭` with no input form. | JS errors, missing build marker, or approval form present. | Screenshots of Safari and Home Screen first launch. |
| **2** | **Existing users with old cached version (`qiyun-mobile-v1`)** | Reset staging to **L** (clear iPhone site data only once here to create the legacy baseline). Open staging URL in Safari; wait for `已启用`; reload once. Add to Home Screen and open from Home Screen icon; wait for `已启用`. Turn on **Airplane Mode (Wi-Fi OFF)** and reopen both Safari and Home Screen app. Turn Airplane Mode OFF. | Both Safari and Home Screen open **L** offline (no build marker, no 持仓/订单/告警/报告 panels). Proves `qiyun-mobile-v1` is actively caching the old page. | Offline launch fails or shows V2 instead of L. | Screenshots of L offline in Safari and Home Screen. |
| **3** | **Online update from legacy cache** | Publish **V2** to the same staging URL (confirm server serves V2 `index.html` and new `sw.js`). In the existing Safari tab, reopen URL; record first load; wait 10s and tap `刷新页面` (or Safari reload) once. Open the existing Home Screen icon; if L appears, wait 10s, swipe it closed in app switcher, and reopen from the same icon. | Both Safari and Home Screen display `mobile-pr34-v2`, all four panels (持仓/订单/告警/报告), and the approvals-disabled notice within at most one reload/reopen — **without clearing data**. | Stays on L after reload/reopen, or requires clearing Safari data. | Screenshots of first load + post-reload in Safari and Home Screen. |
| **4** | **Login & all mobile panels** (run against a test Worker or production after backend deploy) | Enter HTTPS `workers.dev` URL and PAPER password; tap `登录并读取模拟账户`. Inspect 账户概览, 持仓, 订单, 告警, 报告, and 审批. Tap `退出`. | Login succeeds; all 4 panels load (or show isolated per-panel error if an endpoint is unavailable without logging out); 审批 shows `已关闭` and `实盘权限保持关闭` with no form; logout clears session and resets panels. | Login fails on panel error, approval form appears, or logout leaves account data visible. | Screenshots (with no password/token visible) of logged-in panels and post-logout state. |
| **5** | **Online update detection on an open page** | Keep **V2** open in Safari. Publish **R** to staging. Background Safari and return to it (or wait up to 60s). Tap `重新加载 / Reload` when prompted. Then republish **V2** and reload both Safari and Home Screen back to V2. | Notice `有新版本 / New version available` appears; page does **not** reload automatically; tapping `重新加载 / Reload` loads `mobile-pr34-rollback-v1`. | No update notice after 60s, or unsolicited auto-reload. | Screenshot of update notice banner. |
| **6** | **Offline fallback** | Confirm both Safari and Home Screen show `mobile-pr34-v2` online. Enable **Airplane Mode (Wi-Fi OFF)**. Close and reopen Safari tab and Home Screen app. Reconnect. | Both open offline displaying `mobile-pr34-v2`; no private account data is displayed from cache. | Browser offline error, legacy page returned, or private data persisted. | Screenshots of V2 offline in Safari and Home Screen. |
| **7** | **Frontend rollback** | Publish **R** to staging (confirm live `sw.js` SHA-256 equals V2's new `sw.js`). Reopen existing Safari tab and Home Screen app (wait 10s + at most one reload/reopen). Turn on **Airplane Mode (Wi-Fi OFF)** and reopen both. Reconnect. | Both Safari and Home Screen display `mobile-pr34-rollback-v1` online **and** offline; the 4 PR #34 panels are gone; no data clearing required. | Stays on `mobile-pr34-v2` after reload/reopen, or offline rollback fails. | Screenshots of R online and offline in Safari and Home Screen. |
| **8** | **Returning to latest after rollback** | Publish **V2** again to staging. Reopen Safari and Home Screen app (at most one reload/reopen). | Both Safari and Home Screen return to `mobile-pr34-v2` with all 4 panels and approvals-disabled notice. | Stuck on `mobile-pr34-rollback-v1`. | Screenshots of restored V2 in Safari and Home Screen. |
| **9** | **Home Screen standalone behavior & optional Cache Storage check** | Verify Home Screen icon launches in standalone mode, `刷新页面` works, and (if a Mac is available) inspect Safari Web Inspector → Storage → Cache Storage. | Standalone UI renders cleanly within iOS safe-area insets; Cache Storage (if inspected) contains `qiyun-mobile-v2`, no `qiyun-mobile-v1`, and no `/api/*` entries. | Broken layout, non-functional refresh, or `qiyun-mobile-v1` / API entries cached. | Screenshot of standalone Home Screen app (+ optional Web Inspector screenshot). |

*Note on GitHub Pages / CDN `max-age=600`:* If a step appears delayed, first confirm the staging server itself is serving the new files. If CDN caching delays delivery, record the first attempt as delayed/failed, wait 11 minutes without clearing data, retry, and have the owner review before accepting.

---

## 7. Unverified Items & Remaining External Dependencies

The following **cannot** be verified locally on this computer and require the owner's iPhone, repository admin access, or production Cloudflare/GitHub credentials:

1. **Real iPhone Safari & Home Screen PWA behavior (F8.6)** — requires a physical iPhone and an owner-approved HTTPS staging site (and post-deploy verification on production).
2. **GitHub Actions execution** — requires pushing the patch to PR #34 after owner approval.
3. **Repository settings** — adding a required reviewer on the `github-pages` environment, configuring `vars.QIYUN_MOBILE_API_URL`, and making `Mobile PWA cache tests / service-worker-tests` a required status check on `main`.
4. **Cloudflare production secrets & deployment** — verifying `CLOUDFLARE_API_TOKEN` (scoped to Worker + D1 only), `CLOUDFLARE_ACCOUNT_ID`, Worker secrets `MOBILE_PASSWORD` and `PAPER_DATA_KEY`, applying D1 migration `0004` remotely, and deploying `qiyun-mobile-api`.
5. **Authenticated production backend verification** — owner running `scripts/verify_mobile_backend.sh` against the deployed production Worker with `QIYUN_MOBILE_PASSWORD`.
6. **Actual GitHub Pages deployment & live CDN `Cache-Control: max-age=600` behavior**.

---

## 8. Coordinated Deployment Sequence (with Every Approval Point)

1. **[APPROVAL 1 — Push fixes to PR #34]** Apply `0001-pr34-release-blockers-f1-f8.patch` to branch `cursor/remaining-roadmap-delivery-b42a` and push to PR #34.
2. **[GATE — Exact-Head GitHub Actions]** Confirm all workflows pass on the exact new PR head (full acceptance, static audit, Cloudflare mobile backend validation, Mobile PWA cache tests, mobile PWA build with deploy skipped). Record exact SHA, run IDs, and test counts in the PR description (not in a commit).
3. **[APPROVAL 2 — Staging & Real iPhone Test]** Set up isolated HTTPS staging (if not already present) and complete Section 6 on a real iPhone. Record evidence and obtain owner acceptance.
4. **[OWNER ACTION — Repo Settings]** Add required reviewer to `github-pages` environment; set `vars.QIYUN_MOBILE_API_URL`; make `Mobile PWA cache tests` a required check on `main`; confirm Cloudflare secrets exist.
5. **[OWNER ACTION — Production iPhone Baseline]** Open the current production site on the owner's iPhone in Safari and Home Screen PWA to confirm `qiyun-mobile-v1` is cached before release. Record pre-release `main` SHA (`c9d6ae3...`) and live `sw.js` hash.
6. **[APPROVAL 3 — Merge PR #34]** Merge PR #34 into `main`. Because F1 is in place, merging does **not** deploy the PWA or backend.
7. **[OWNER ACTION — D1 Backup]** Record D1 Time Travel bookmark (`wrangler d1 time-travel info qiyun-paper`) and export a backup (`wrangler d1 export qiyun-paper --remote`).
8. **[APPROVAL 4 — Deploy Backend First]** Manually run `Deploy free Cloudflare mobile backend` with `confirm_deploy: yes`. Confirm unauthenticated post-deploy checks pass.
9. **[OWNER ACTION — Verify Backend]** Run `QIYUN_MOBILE_API_URL=https://<worker>.workers.dev QIYUN_MOBILE_PASSWORD=<secret> ./scripts/verify_mobile_backend.sh`. All checks must pass (including `/api/approvals` returning 403 `mobile_approvals_disabled`). If any check fails, roll back the Worker and stop.
10. **[APPROVAL 5 — Deploy Frontend]** Manually run `Deploy free mobile PWA` on `main` with `confirm_deploy: yes` and approve the `github-pages` environment reviewer gate. (Pre-deploy `/health` check and `cache-tests` gate run automatically.)
11. **[OWNER ACTION — Production iPhone Verification]** On the pre-seeded iPhone (without clearing data), verify upgrade to `mobile-pr34-v2`, login, all 4 panels, approvals disabled, offline fallback, Home Screen PWA, and live `sw.js` SHA-256.

---

## 9. Rollback Instructions

### 9.1 Backend Worker Rollback
- Run `npx wrangler rollback` (or Cloudflare Dashboard → Workers → `qiyun-mobile-api` → Deployments → Rollback) to restore the previous Worker version.
- Safe because migration `0004` is purely additive and ignored by the old Worker.

### 9.2 D1 Migration `0004` Rollback Policy
- D1 migrations are **forward-only** (no `down` migration).
- **Do not drop** `paper_orders`, `paper_alerts`, `paper_reports`, or `paper_approvals` during a rollback.
- If a catastrophic database issue requires restoring pre-deploy state, restore to the pre-deploy Time Travel bookmark recorded in Step 7 (note: Time Travel rewinds the entire D1 database, including any paper data written after the bookmark) or restore from the exported SQL backup.

### 9.3 Frontend Rollback (Preserving the New Network-First `mobile/sw.js`)
- **Never** do a blanket `git revert` of the PR #34 merge commit or restore the legacy `qiyun-mobile-v1` `mobile/sw.js`.
- Run:
  ```bash
  git fetch origin
  git switch -c rollback/mobile-pr34 origin/main
  export RELEASED_SHA="$(git rev-parse HEAD)"
  python3 scripts/rollback_mobile_frontend.py --to c9d6ae3bf10cf46eda7deeba8a8bb9bc7550d8e7 --version mobile-pr34-rollback-v1
  git diff --exit-code "$RELEASED_SHA" -- mobile/sw.js
  node --check mobile/sw.js
  node --test tests/mobile_pwa/service-worker.test.cjs
  ```
- **[APPROVAL]** Push, pass CI on the rollback commit, merge to `main`, manually dispatch `Deploy free mobile PWA` with `confirm_deploy: yes`, approve `github-pages`, and verify `mobile-pr34-rollback-v1` + unchanged `sw.js` SHA-256 on the returning iPhone.

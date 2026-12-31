# PR #34 Chromium 147 offline-cache investigation

Base: `83e4e755a3657b7435f4e546478defa1611b3b39`
Scope: local only. `mobile/sw.js` was not changed. Nothing was committed or pushed.

## Conclusion

The CI failure reproduces locally and is deterministic on Chromium 147. It is not caused by the headless shell specifically, and it is not an HTTP-cache hit.

On Chromium 147, `context.setOffline(true)` does make the page offline, and the first service-worker fetch after that fails as expected. After an offline navigation, later fetches initiated by the service worker reach the local server again, even though `navigator.onLine` is still false and page fetches that bypass the service worker still fail. The worker therefore takes the network-success path and returns the icon without `X-Qiyun-Cache: offline`.

When the server actually drops connections, the same Chromium 147 builds serve the cached icon with `X-Qiyun-Cache: offline` after navigation. The product fallback works for a real connection failure. The failing assertion is caused by Chromium 147 offline emulation not continuing to apply to service-worker-initiated requests after an offline navigation.

`cache: "no-cache"` does not fix the failing assertion. The smallest safe proposal is a test-only change that keeps the existing offline assertion and makes it stricter. It does not change `mobile/sw.js`.

## Reproduction

Fresh clone: `/workspace/qiyun-release/offline-fix/repo`, detached at `83e4e755a3657b7435f4e546478defa1611b3b39`. Push URL is `DISABLED`.

Toolchain:

- Playwright 1.59.1 at `/tmp/pwa-tests/node_modules/playwright`
- Headless shell: `/home/box/.cache/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-linux64/chrome-headless-shell`, Chrome for Testing 147.0.7727.15, build v1217
- Full Chromium: `/home/box/.cache/ms-playwright/chromium-1217/chrome-linux64/chrome`, 147.0.7727.15
- System Chrome: 157.0.8103.78
- Local Node: v24.24.0. The workflow uses Node 22. The same local Node fails on 147 and passes on 157, so Node 24 is not the difference between those browsers.

Workflow commands mirrored:

```
npm install --prefix "$RUNNER_TEMP/pwa-tests" --no-audit --no-fund playwright@1.59.1
playwright install chromium
export PLAYWRIGHT_MODULE=.../playwright
PWA_USE_BUNDLED_BROWSER=1 node --test tests/mobile_pwa/service-worker.test.cjs
```

`PWA_USE_BUNDLED_BROWSER=1` leaves `executablePath` undefined, so Playwright 1.59.1 uses the headless shell.

| Browser | Suite runs | Result |
| --- | --- | --- |
| Headless shell 147.0.7727.15, CI env | 20 | 20 failed, 0 passed. Only `offline: serves the last online shell and assets, then recovers online`. 8/9. `tests/mobile_pwa/service-worker.test.cjs:365`, `icon.cache` actual null, expected `offline`. |
| Full Chromium 147.0.7727.15 | 10 | 10 failed, same assertion |
| Chrome 157.0.8103.78 | 10 | 10 passed |

Logs: `logs/repro-headless-shell-147.log`, `logs/repro-full-chromium-147.log`, `logs/repro-chrome-157.log`.

Docker/podman is not installed. It was not needed, because the failure reproduced on this host with the CI browser build.

## Request flow

Instrumented copies only, under `experiment/`. The service worker logs whether `fetchPublic` completed or `networkFirst` caught. The test server logs requests received during the offline icon fetch.

Headless shell 147, instrumented offline test (`logs/instrumented-headless-shell-147.log`):

```
[SW] fetchPublic start .../index.html
[SW] networkFirst catch .../index.html TypeError: Failed to fetch
[SW] fetchPublic start .../index.html
[SW] fetchPublic done .../index.html 200 basic
[SW] fetchPublic start .../icon.svg
[SW] fetchPublic done .../icon.svg 200 basic
DIAG icon {"status":200,"cache":null,"textLen":362}
DIAG requests during offline icon ["GET /a-share-quant-system/icon.svg cache= pragma="]
```

Full Chromium 147 is the same pattern (`logs/instrumented-full-chromium-147.log`).

Chrome 157 (`logs/instrumented-chrome-157.log`):

```
[SW] networkFirst catch .../index.html TypeError: Failed to fetch
[SW] networkFirst catch .../icon.svg TypeError: Failed to fetch
DIAG icon {"status":200,"cache":"offline","textLen":362}
DIAG requests during offline icon []
```

The handler ran in both cases. On 147 the offline icon fetch completed with HTTP 200 and the server received that request. On 157 the worker fetch failed and fell back to the cache.

### CDP

Page CDP `Network` session, logs `logs/cdp3-shell147.log`, `logs/cdp3-chrome147.log`, `logs/cdp3-chrome157.log`.

After `setOffline(true)`, `navigator.onLine` was false on all three browsers.

Headless shell 147, after offline:

```
SW networkFirst catch .../index.html TypeError: Failed to fetch
CDP response url=/ status=200 fromDiskCache=false fromServiceWorker=true swMarker=offline
HIT GET /a-share-quant-system/index.html
CDP response url=/index.html status=200 fromDiskCache=false fromServiceWorker=true swMarker=""
CDP response url=/index.html?source=home status=200 fromDiskCache=false fromServiceWorker=true swMarker=""
HIT GET /a-share-quant-system/icon.svg
CDP response url=/icon.svg status=200 fromDiskCache=false fromServiceWorker=true swMarker=""
offline icon {"status":200,"marker":null}
```

Full Chromium 147 matches that. Chrome 157 has no server hits after offline, every offline SW fetch catches `Failed to fetch`, and the icon responses are `fromServiceWorker=true`, `fromDiskCache=false`, marker `offline`.

The failing 147 icon response is delivered by the service worker, not from the HTTP disk cache, and the origin server received the request while the context was offline.

Service-worker CDP targets could not be attached through `context.newCDPSession(worker)` (`page: expected Page or Frame`). Browser-level auto-attach did not expose `Network.enable` on the browser target. Page-target CDP plus server hits and SW console logs were sufficient.

### Navigation is the trigger

`logs/offline-order.log`, headless shell 147:

- Offline icon fetches before any offline navigation: marker `offline`, no icon request at the server.
- After an offline navigation: later icon fetch marker null, server receives `GET /a-share-quant-system/icon.svg`.
- Waiting 2 seconds offline without navigation: icon still marker `offline`.

`logs/offline-nav-effect.log`:

Headless shell 147 and full Chromium 147:

```
offline before navigation: onLine=false, icon marker=offline, api Failed to fetch, bypass Failed to fetch, hits=[]
navigation /: 200, hits=[]
offline after navigation: onLine=false, icon marker=null, api Failed to fetch, bypass Failed to fetch, hits=[icon.svg]
```

Chrome 157 after navigation: icon marker remains `offline`, API and bypass fetches still fail, no icon hit.

So offline emulation still applies to page requests after the navigation. It stops applying to later service-worker-initiated fetches on Chromium 147.

### Real connection failure

`logs/server-down.log`: server destroys sockets, browser is not put offline with `setOffline`. After the same navigations, icon marker is `offline` on headless shell 147, full Chromium 147, and Chrome 157, for base, `no-cache`, and `no-store`.

## Alternatives

| Candidate | Evidence | Result |
| --- | --- | --- |
| `cache: "no-cache"` | Offline test, 5 runs each: shell 147 0/5, full 147 0/5, Chrome 157 5/5. Same null marker on 147. | Does not fix CI failure. Online, it revalidates: request sends `Cache-Control: max-age=0` and `If-None-Match`, so a warm ETag can return 304. |
| `cache: "no-store"` (current `sw.js`) | Same offline results as base: 147 fails, 157 passes. | Current code. On 147 the wire request has empty cache/pragma and no `If-None-Match`. On 157, `no-store` is sent as `Cache-Control: no-cache` and `Pragma: no-cache`, still no `If-None-Match`. This header difference is not the offline failure: the 147 request reached the server. |
| `cache: "reload"` | 147 offline 0/5, 157 5/5. | Does not fix 147. |
| Default cache / `force-cache` | Chrome 157 offline test fails earlier: after reload, build is `mobile-pr34-v2`, expected `mobile-pr34-v3`. Default-mode icon fetches did not reach the server while fresh under `max-age=600`. | Worse freshness. Not a fix. |
| HTTP cache serving the offline icon | CDP `fromDiskCache=false`; server received the icon while offline. | Rejected. |
| `setOffline` never applying to SW | Before navigation, 147 SW icon fetch fails and returns marker `offline`. | Rejected as a blanket explanation. The leak starts after an offline navigation. |
| Test timing / `expectCached` race | Failure is 20/20 and 10/10, not intermittent. | Rejected. |
| Marker header name | First offline navigation on 147 returns `x-qiyun-cache: offline`. Later navigations return null. Chrome 157 returns `offline` for both. | Header name is readable. |
| Navigation preload | `mobile/sw.js` does not enable navigation preload. | Not involved. |
| `cache.put` race | The missing marker is the network-success path. Fallback `markOffline` is what adds the header. | Not the cause. |

Cache-mode results: `logs/cache-mode-variants.log`. Header/304 observations: `logs/header-modes.log`.

## Proposed fix

Do not change `mobile/sw.js`.

Proposed patch: `/workspace/qiyun-release/offline-fix/proposed/offline-test.patch`

SHA-256: `955a51818ed667b25362ef89f85eab76f209b4ed5df5983f02be8bca05a775e9`

It applies cleanly to `83e4e755`. It only edits `tests/mobile_pwa/service-worker.test.cjs`.

The existing assertion `assert.equal(icon.cache, "offline")` stays. While offline, the test aborts only requests whose `serviceWorker()` is set, so Chromium 147 cannot satisfy the SW fetch from the network. Page requests are not aborted. The route is removed before going back online.

Added assertions, all stronger:

- each offline navigation response must include `x-qiyun-cache: offline`
- the server must not receive `icon.svg` during the offline icon fetch
- the offline manifest response must also have marker `offline`

Added test: `connection failure: cached shell and assets stay marked offline after navigation`. It drops server connections instead of using `setOffline`, then requires the offline marker on navigations, icon, and manifest.

```diff
--- a/tests/mobile_pwa/service-worker.test.cjs
+++ b/tests/mobile_pwa/service-worker.test.cjs
@@ -356,20 +356,69 @@
   await expectCached(next);
 
   await context.setOffline(true);
+  // Chromium 147 can let service-worker-initiated fetches reach the network
+  // after an offline navigation, even though context.setOffline(true) still
+  // makes navigator.onLine false and still blocks page fetches. Abort only
+  // those service-worker requests so this assertion continues to require the
+  // cached offline fallback. Do not abort page requests.
+  const abortServiceWorkerNetwork = route => {
+    if (route.request().serviceWorker()) return route.abort("internetdisconnected");
+    return route.continue();
+  };
+  await context.route("**", abortServiceWorkerNetwork);
   for (const suffix of ["", "index.html", "index.html?source=home"]) {
     const response = await page.goto(origin + BASE + suffix);
     assert.equal(response.status(), 200);
+    assert.equal(response.headers()["x-qiyun-cache"], "offline");
     assert.equal(await version(), "mobile-pr34-v3");
   }
+  const beforeIcon = requests.length;
   const icon = await fetchText("./icon.svg");
   assert.equal(icon.cache, "offline");
   assert.equal(icon.text, next["icon.svg"].toString());
-  assert.equal((await fetchText("./manifest.webmanifest")).status, 200);
+  assert.deepEqual(
+    requests.slice(beforeIcon).filter(entry => entry.includes("/icon.svg")),
+    [],
+    "offline icon must be served by the service worker cache, not the network"
+  );
+  const manifest = await fetchText("./manifest.webmanifest");
+  assert.equal(manifest.status, 200);
+  assert.equal(manifest.cache, "offline");
 
+  await context.unroute("**", abortServiceWorkerNetwork);
   await context.setOffline(false);
   deployed = current;
   await page.reload();
   assert.equal(await version(), CURRENT_BUILD);
+});
+
+test("connection failure: cached shell and assets stay marked offline after navigation", async () => {
+  await open();
+  const next = changedRelease("mobile-pr34-v3");
+  deployed = next;
+  await page.reload();
+  assert.equal(await version(), "mobile-pr34-v3");
+  await fetchText("./icon.svg");
+  await expectCached(next);
+
+  // Drop connections instead of relying on offline emulation.
+  down = true;
+  for (const suffix of ["", "index.html", "index.html?source=home"]) {
+    const response = await page.goto(origin + BASE + suffix);
+    assert.equal(response.status(), 200);
+    assert.equal(response.headers()["x-qiyun-cache"], "offline");
+    assert.equal(await version(), "mobile-pr34-v3");
+  }
+  const icon = await fetchText("./icon.svg");
+  assert.equal(icon.cache, "offline");
+  assert.equal(icon.text, next["icon.svg"].toString());
+  const manifest = await fetchText("./manifest.webmanifest");
+  assert.equal(manifest.status, 200);
+  assert.equal(manifest.cache, "offline");
+  down = false;
+  deployed = current;
+  await page.reload();
+  assert.equal(await version(), CURRENT_BUILD);
 });
```

## Verification of the proposal

Local copy: `experiment/variants/proposed`. `mobile/sw.js` is identical to `83e4e755`.

`scripts/check_mobile_paper_safety.py`: passed.

| Suite | Headless shell 147 | Full Chromium 147 | Chrome 157 |
| --- | --- | --- | --- |
| Worker, 5 tests | 20/20 runs passed | not browser-specific; 20/20 | 20/20 |
| UI, 4 tests | 20/20 | 19/20 in the first batch, then 20/20 on repeat; baseline also 20/20 on repeat | 20/20 |
| SW, 10 tests including the new one | 20/20 | 20/20 clean rerun | 20/20 |

The first full-Chromium 147 UI batch had one failure: `F5: malicious XSS payloads...`, `anchor payload should render literally as text`. It did not recur in 20 repeats of the proposed tree or 20 repeats of the baseline tree. It is unrelated to the service-worker change, which does not touch UI code.

The first full-Chromium 147 SW log, `logs/proposed-chrome147-sw.log`, was interleaved because the original runner continued after its command returned and overlapped a continuation. That log is not the acceptance count. The clean rerun is `logs/proposed-chrome147-sw-clean.log`: 20/20, 10/10 tests each time.

Other logs: `logs/proposed-shell147-*.log`, `logs/proposed-chrome157-*.log`, `logs/proposed-safety.log`, `logs/ui-chrome147-proposed-repeat.log`, `logs/ui-chrome147-baseline-repeat.log`.

## CI hardening proposal

Proposal only. Not applied.

- Keep Playwright 1.59.1, and record the browser build (`chromium-headless-shell` v1217 / 147.0.7727.15) in the job log.
- Run the service-worker suite on both the headless shell and full Chromium. The failure is Chromium 147, not specific to the shell.
- Do not treat `context.setOffline(true)` alone as proof that service-worker fetches are offline on Chromium 147 after a navigation. Keep the connection-drop test as an independent check.
- A newer Chrome can hide this emulation bug, as Chrome 157 does, but that is not a product fix and was not required once the test blocks service-worker network access during the offline assertion.

## Not verified

- iPhone Safari is still unverified.
- GitHub Actions has not been run on this proposed test patch.
- The Chromium source change that causes offline emulation to stop applying to service-worker fetches after navigation was not identified. The behavior is established by the logs above.
- Production deployment was not performed and is not claimed.

## Remote state

`git ls-remote` shows `refs/pull/34/head` = `83e4e755a3657b7435f4e546478defa1611b3b39`. Local clone is the same commit, clean, push disabled. No push, merge, or deploy was performed.

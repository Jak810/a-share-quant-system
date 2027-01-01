#!/usr/bin/env node
// Browser tests for the Qiyun mobile service worker.
// These tests run in Chromium only and do not establish iPhone Safari compatibility.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const http = require("node:http");
const {execFileSync} = require("node:child_process");
const {test, before, after, beforeEach, afterEach} = require("node:test");

function loadPlaywright() {
  const candidates = [
    process.env.PLAYWRIGHT_MODULE,
    "playwright",
    "playwright-core",
    "/usr/local/lib/pnpm/5/.pnpm/playwright-core@1.59.1/node_modules/playwright-core"
  ].filter(Boolean);
  for (const candidate of candidates) {
    try { return require(candidate); } catch (error) {
      if (error.code !== "MODULE_NOT_FOUND") throw error;
    }
  }
  throw new Error("Playwright is required. Install playwright or set PLAYWRIGHT_MODULE.");
}
const {chromium} = loadPlaywright();

const ROOT = path.resolve(__dirname, "../..");
const BASE = "/a-share-quant-system/";
const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".webmanifest": "application/manifest+json",
  ".svg": "image/svg+xml"
};
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

function stressEnabled() {
  return process.env.QIYUN_STRESS === "1";
}

async function stressPause() {
  if (!stressEnabled()) return;
  const delay = Math.floor(Math.random() * 450);
  if (delay) await sleep(delay);
}

function readDir(dir) {
  const files = {};
  for (const entry of fs.readdirSync(dir, {withFileTypes: true})) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      for (const [name, data] of Object.entries(readDir(full))) files[entry.name + "/" + name] = data;
    } else files[entry.name] = fs.readFileSync(full);
  }
  return files;
}
function writeDir(dir, files) {
  for (const [name, data] of Object.entries(files)) {
    const full = path.join(dir, name);
    fs.mkdirSync(path.dirname(full), {recursive: true});
    fs.writeFileSync(full, data);
  }
}
function git(cwd, ...args) {
  return execFileSync("git", ["-C", cwd, ...args], {encoding: "utf8", stdio: ["ignore", "pipe", "pipe"]}).trim();
}

const legacy = readDir(path.join(__dirname, "fixtures", "legacy"));
const current = readDir(path.join(ROOT, "mobile"));
const CURRENT_BUILD = current["index.html"].toString().match(/<span id="build-version" data-build="([^"]+)"/)[1];
const ROLLBACK_BUILD = CURRENT_BUILD === "test-rollback-a" ? "test-rollback-b" : "test-rollback-a";

function changedRelease(version) {
  const files = {...current};
  files["index.html"] = Buffer.from(current["index.html"].toString().replaceAll(CURRENT_BUILD, version));
  files["icon.svg"] = Buffer.from(current["icon.svg"].toString().replace("</svg>", "<!-- " + version + " --></svg>"));
  return files;
}

let rollback, tmp, browser;
let server, origin, context, page, deployed, down, stalled, failStatus, requests;

function buildRollback() {
  const repo = path.join(tmp, "repo");
  fs.mkdirSync(repo, {recursive: true});
  git(repo, "init", "-q");
  git(repo, "config", "user.email", "test@example.invalid");
  git(repo, "config", "user.name", "Local test");
  git(repo, "config", "commit.gpgsign", "false");
  writeDir(path.join(repo, "mobile"), legacy);
  git(repo, "add", ".");
  git(repo, "commit", "-qm", "legacy");
  const previous = git(repo, "rev-parse", "HEAD");
  writeDir(path.join(repo, "mobile"), current);
  fs.writeFileSync(path.join(repo, "mobile", "added-in-release.txt"), "new release only");
  fs.mkdirSync(path.join(repo, "scripts"));
  fs.copyFileSync(path.join(ROOT, "scripts", "rollback_mobile_frontend.py"),
                  path.join(repo, "scripts", "rollback_mobile_frontend.py"));
  git(repo, "add", ".");
  git(repo, "commit", "-qm", "release");
  execFileSync(process.env.PYTHON || "python3", [
    path.join(repo, "scripts", "rollback_mobile_frontend.py"),
    "--to", previous, "--version", ROLLBACK_BUILD
  ], {encoding: "utf8"});
  return readDir(path.join(repo, "mobile"));
}

before(async () => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "qiyun-pwa-"));
  const executablePath = process.env.CHROME_PATH ||
    (process.env.PWA_USE_BUNDLED_BROWSER === "1" ? undefined :
      (fs.existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : undefined));
  const args = process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : [];
  browser = await chromium.launch({headless: true, executablePath, args});
  console.log("# Browser: " + browser.browserType().name() + " " + browser.version() +
              " (not iPhone Safari)");
});
after(async () => {
  if (browser) await browser.close();
  if (tmp) fs.rmSync(tmp, {recursive: true, force: true});
});

beforeEach(async () => {
  deployed = current;
  down = false; stalled = false; failStatus = 0; requests = [];
  server = http.createServer((req, res) => {
    if (down) { req.socket.destroy(); return; }
    const url = new URL(req.url, "http://localhost");
    const respond = () => {
    requests.push(req.method + " " + url.pathname + url.search);
    if (stalled) return;
    if (url.pathname.startsWith(BASE + "api/")) {
      res.writeHead(200, {"Content-Type": "application/json", "Cache-Control": "max-age=600"});
      res.end(JSON.stringify({private: "account-data"}));
      return;
    }
    if (!url.pathname.startsWith(BASE)) { res.writeHead(404); res.end("missing"); return; }
    if (failStatus) { res.writeHead(failStatus); res.end("server error"); return; }
    let name = url.pathname.slice(BASE.length) || "index.html";
    const data = deployed[name];
    if (!data) { res.writeHead(404); res.end("missing"); return; }
    const send = () => {
      res.writeHead(200, {
        "Content-Type": TYPES[path.extname(name)] || "application/octet-stream",
        "Cache-Control": "max-age=600"
      });
      res.end(data);
    };
    send();
    };
    if (stressEnabled() && !stalled) {
      stressPause().then(respond, respond);
      return;
    }
    respond();
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  origin = "http://127.0.0.1:" + server.address().port;
  context = await browser.newContext({serviceWorkers: "allow"});
  page = await context.newPage();
  page.on("pageerror", error => { pageErrors.push(error.message); });
  if (stressEnabled()) {
    const client = await context.newCDPSession(page);
    await client.send("Emulation.setCPUThrottlingRate", {rate: 4});
  }
});
let pageErrors = [];
afterEach(async () => {
  if (context) await context.close();
  if (server) {
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
  const errors = pageErrors;
  pageErrors = [];
  assert.deepEqual(errors, [], "page JavaScript errors");
});

async function until(fn, message, timeout = 10000) {
  const start = Date.now();
  let last;
  while (Date.now() - start < timeout) {
    try {
      if (await fn()) return;
    } catch (error) { last = error; }
    await sleep(100);
  }
  throw new Error("Timed out: " + message + (last ? " (" + last.message + ")" : ""));
}

async function open(suffix = "") {
  await page.goto(origin + BASE + suffix);
  await page.evaluate(async () => { await navigator.serviceWorker.ready; });
  try {
    await until(() => page.evaluate(() => !!navigator.serviceWorker.controller), "service worker control", 2000);
  } catch (_) {
    // Allow a worker that only controls pages after reload to reach the behavioral assertions.
    await page.reload();
  }
  await until(() => page.evaluate(() => !!navigator.serviceWorker.controller), "service worker control");
}
async function version() {
  return page.evaluate(() => {
    const marker = document.getElementById("build-version");
    if (marker) return marker.dataset.build;
    return document.querySelector("script") && document.documentElement.innerHTML.includes("loadControlPanels")
      ? "unmarked-pr34" : "legacy";
  });
}
async function cacheNames() {
  return page.evaluate(async () => (await caches.keys()).sort());
}
async function cacheEntries(name = "qiyun-mobile-v2") {
  return page.evaluate(async cacheName => {
    const cache = await caches.open(cacheName);
    const result = {};
    for (const request of await cache.keys()) {
      result[new URL(request.url).pathname] = await (await cache.match(request)).text();
    }
    return result;
  }, name);
}
async function expectCached(files) {
  await until(async () => {
    const entries = await cacheEntries();
    return entries[BASE + "index.html"] === files["index.html"].toString();
  }, "cached HTML matches deployed content");
}
async function workerInfo() {
  return page.evaluate(() => new Promise(resolve => {
    const channel = new MessageChannel();
    const done = value => { clearTimeout(timer); try { channel.port1.close(); } catch (_) {} resolve(value); };
    const timer = setTimeout(() => done(null), 3000);
    channel.port1.onmessage = event => done(event.data);
    const controller = navigator.serviceWorker.controller;
    if (!controller) { done(null); return; }
    controller.postMessage({type: "QIYUN_CACHE_INFO"}, [channel.port2]);
  }));
}
async function seedLegacy() {
  deployed = legacy;
  // The legacy worker does not claim clients; a reload is needed to control the page.
  await page.goto(origin + BASE);
  await page.evaluate(async () => { await navigator.serviceWorker.ready; });
  await page.reload();
  await until(() => page.evaluate(() => !!navigator.serviceWorker.controller), "legacy service worker control");
  assert.equal(await version(), "legacy");
  await until(async () => (await cacheNames()).includes("qiyun-mobile-v1"), "legacy cache");
  assert.deepEqual(await cacheNames(), ["qiyun-mobile-v1"]);
}
async function migrate() {
  await page.goto(origin + BASE);
  await page.evaluate(async () => {
    const reg = await navigator.serviceWorker.getRegistration();
    if (reg) await reg.update();
  });
  await until(async () => {
    const names = await cacheNames();
    if (!names.includes("qiyun-mobile-v2") || names.includes("qiyun-mobile-v1")) return false;
    const info = await workerInfo();
    return info && info.cache === "qiyun-mobile-v2";
  }, "migration to network-first worker");
  await page.reload();
}
async function fetchText(relative, options) {
  return page.evaluate(async ({relative, options}) => {
    try {
      const response = await fetch(relative, options);
      return {status: response.status, text: await response.text(), cache: response.headers.get("X-Qiyun-Cache")};
    } catch (error) {
      return {error: String(error)};
    }
  }, {relative, options});
}

test("first install: precaches only the public shell and shows the build without login", async () => {
  await open();
  assert.equal(await version(), CURRENT_BUILD);
  await page.click("#open-settings");
  assert.equal(await page.locator("#build-version").isVisible(), true);
  assert.deepEqual(await cacheNames(), ["qiyun-mobile-v2"]);
  assert.deepEqual(Object.keys(await cacheEntries()).sort(),
    [BASE + "icon.svg", BASE + "index.html", BASE + "manifest.webmanifest"].sort());
  assert.deepEqual(await workerInfo(), {cache: "qiyun-mobile-v2", strategy: "network-first"});
  assert.equal(await page.locator("#update-notice").isVisible(), false);
  assert.equal(await page.evaluate(async () =>
    (await navigator.serviceWorker.getRegistration()).updateViaCache), "none");
  await context.setOffline(true);
  await page.reload();
  assert.equal(await version(), CURRENT_BUILD);
});

test("legacy migration: qiyun-mobile-v1 users receive the release and lose only old Qiyun caches", async () => {
  await seedLegacy();
  await page.evaluate(async () => {
    await (await caches.open("another-project-cache")).put("./unrelated", new Response("keep"));
    await (await caches.open("qiyun-mobile-v0")).put("./obsolete", new Response("delete"));
  });
  deployed = current;
  await page.goto(origin + BASE);
  // The browser checks for a worker update on navigation; neither the tester nor
  // the test clears site data or forces an update here.
  await until(async () => {
    const names = await cacheNames();
    return names.includes("qiyun-mobile-v2") && !names.includes("qiyun-mobile-v1");
  }, "automatic migration on navigation and legacy cache deletion");
  const info = await workerInfo();
  assert.deepEqual(info, {cache: "qiyun-mobile-v2", strategy: "network-first"});
  await page.reload();
  assert.equal(await version(), CURRENT_BUILD);
  assert.equal(await page.locator("#positions").count(), current["index.html"].toString().includes('id="positions"') ? 1 : 0);
  assert.deepEqual(await cacheNames(), ["another-project-cache", "qiyun-mobile-v2"]);
  await expectCached(current);
});

test("deployment: returning users get new HTML and assets despite HTTP max-age=600", async () => {
  await open();
  await page.reload();
  await fetchText("./icon.svg");
  await fetchText("./manifest.webmanifest");
  const next = changedRelease("mobile-pr34-v3");
  next["manifest.webmanifest"] = Buffer.from(current["manifest.webmanifest"].toString().replace("启运量化", "启运量化 v3"));
  deployed = next;
  assert.deepEqual(next["sw.js"], current["sw.js"], "content-only deployment");

  await page.close();
  page = await context.newPage();
  await page.goto(origin + BASE);
  assert.equal(await version(), "mobile-pr34-v3");
  assert.equal((await fetchText("./icon.svg")).text, next["icon.svg"].toString());
  assert.equal((await fetchText("./manifest.webmanifest")).text, next["manifest.webmanifest"].toString());
  await page.goto(origin + BASE + "index.html?source=home");
  assert.equal(await version(), "mobile-pr34-v3");
  await expectCached(next);
  assert.deepEqual(await cacheNames(), ["qiyun-mobile-v2"]);
});

test("update detection: an open page prompts for content and worker updates without losing its state", async () => {
  await open();
  await expectCached(current);
  await page.fill("#api-url", "https://example.workers.dev");

  const next = changedRelease("mobile-pr34-v3");
  deployed = next;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page.locator("#update-notice").waitFor({state: "visible"});
  assert.equal(await version(), CURRENT_BUILD, "no automatic reload");
  assert.equal(await page.inputValue("#api-url"), "https://example.workers.dev");
  await Promise.all([page.waitForNavigation(), page.click("#update-reload")]);
  await until(async () => (await version()) === "mobile-pr34-v3", "prompt reload");
  await until(async () => !(await page.locator("#update-notice").isVisible()), "update notice hidden after reload");
  assert.equal(await page.locator("#update-notice").isVisible(), false);

  const third = changedRelease("mobile-pr34-v4");
  third["sw.js"] = Buffer.from(current["sw.js"].toString().replaceAll("qiyun-mobile-v2", "qiyun-mobile-v3"));
  deployed = third;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.locator("#update-notice").waitFor({state: "visible"});
  await until(async () => {
    const info = await workerInfo();
    return info && info.cache === "qiyun-mobile-v3";
  }, "new worker activation", 20000);
  await until(async () => JSON.stringify(await cachesList()) === JSON.stringify(["qiyun-mobile-v3"]), "v2 deletion", 20000);
  await Promise.all([page.waitForNavigation(), page.click("#update-reload")]);
  assert.equal(await version(), "mobile-pr34-v4");
});
function cachesList() { return cacheNames(); }

test("automatic update: online and visibilitychange are handled by the page, not the test", async () => {
  await open();
  await expectCached(current);
  await until(() => page.evaluate(async () => !!(await navigator.serviceWorker.getRegistration())), "service worker registration");
  const third = changedRelease("mobile-pr34-v4");
  third["sw.js"] = Buffer.from(current["sw.js"].toString().replaceAll("qiyun-mobile-v2", "qiyun-mobile-v3"));
  deployed = third;
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", {configurable: true, get: () => "visible"});
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.locator("#update-notice").waitFor({state: "visible"});
  await until(async () => {
    const info = await workerInfo();
    return info && info.cache === "qiyun-mobile-v3";
  }, "visibilitychange worker activation", 20000);
  assert.equal(await version(), CURRENT_BUILD, "no automatic reload");

  await page.reload();
  await open();
  await until(() => page.evaluate(async () => !!(await navigator.serviceWorker.getRegistration())), "service worker registration after reload");
  const fourth = changedRelease("mobile-pr34-v5");
  fourth["sw.js"] = Buffer.from(current["sw.js"].toString().replaceAll("qiyun-mobile-v2", "qiyun-mobile-v4"));
  deployed = fourth;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.locator("#update-notice").waitFor({state: "visible"});
  await until(async () => {
    const info = await workerInfo();
    return info && info.cache === "qiyun-mobile-v4";
  }, "online worker activation", 20000);
  assert.equal(await page.locator("#update-notice").isVisible(), true);
});

test("offline: serves the last online shell and assets, then recovers online", async () => {
  await open();
  const next = changedRelease("mobile-pr34-v3");
  deployed = next;
  await page.reload();
  assert.equal(await version(), "mobile-pr34-v3");
  await fetchText("./icon.svg");
  await expectCached(next);

  await context.setOffline(true);
  // Chromium 147 can let service-worker-initiated fetches reach the network
  // after an offline navigation, even though context.setOffline(true) still
  // makes navigator.onLine false and still blocks page fetches. Abort only
  // those service-worker requests so this assertion continues to require the
  // cached offline fallback. Do not abort page requests.
  const abortServiceWorkerNetwork = route => {
    if (route.request().serviceWorker()) return route.abort("internetdisconnected");
    return route.continue();
  };
  await context.route("**", abortServiceWorkerNetwork);
  for (const suffix of ["", "index.html", "index.html?source=home"]) {
    const response = await page.goto(origin + BASE + suffix);
    assert.equal(response.status(), 200);
    assert.equal(response.headers()["x-qiyun-cache"], "offline");
    assert.equal(await version(), "mobile-pr34-v3");
  }
  const beforeIcon = requests.length;
  const icon = await fetchText("./icon.svg");
  assert.equal(icon.cache, "offline");
  assert.equal(icon.text, next["icon.svg"].toString());
  assert.deepEqual(
    requests.slice(beforeIcon).filter(entry => entry.includes("/icon.svg")),
    [],
    "offline icon must be served by the service worker cache, not the network"
  );
  const manifest = await fetchText("./manifest.webmanifest");
  assert.equal(manifest.status, 200);
  assert.equal(manifest.cache, "offline");

  await context.unroute("**", abortServiceWorkerNetwork);
  await context.setOffline(false);
  deployed = current;
  await page.reload();
  assert.equal(await version(), CURRENT_BUILD);
});

test("connection failure: cached shell and assets stay marked offline after navigation", async () => {
  await open();
  const next = changedRelease("mobile-pr34-v3");
  deployed = next;
  await page.reload();
  assert.equal(await version(), "mobile-pr34-v3");
  await fetchText("./icon.svg");
  await expectCached(next);

  // Drop connections instead of relying on offline emulation.
  down = true;
  for (const suffix of ["", "index.html", "index.html?source=home"]) {
    const response = await page.goto(origin + BASE + suffix);
    assert.equal(response.status(), 200);
    assert.equal(response.headers()["x-qiyun-cache"], "offline");
    assert.equal(await version(), "mobile-pr34-v3");
  }
  const icon = await fetchText("./icon.svg");
  assert.equal(icon.cache, "offline");
  assert.equal(icon.text, next["icon.svg"].toString());
  const manifest = await fetchText("./manifest.webmanifest");
  assert.equal(manifest.status, 200);
  assert.equal(manifest.cache, "offline");
  down = false;
  deployed = current;
  await page.reload();
  assert.equal(await version(), CURRENT_BUILD);
});

test("server errors: 404 is not cached; 503 and timeout fall back to the saved shell", async () => {
  await open();
  await expectCached(current);
  failStatus = 404;
  assert.equal((await fetchText("./index.html")).status, 404);
  await expectCached(current);

  failStatus = 503;
  const unavailable = await fetchText("./index.html");
  assert.equal(unavailable.status, 200);
  assert.equal(unavailable.cache, "offline");
  assert.equal(unavailable.text, current["index.html"].toString());

  failStatus = 0;
  stalled = true;
  const slow = await fetchText("./index.html");
  assert.equal(slow.status, 200);
  assert.equal(slow.cache, "offline");
  stalled = false;
  server.closeAllConnections();
});

test("rollback: restores previous content, retains the new worker, and reaches users with different caches", async () => {
  rollback = buildRollback();
  assert.deepEqual(rollback["sw.js"], current["sw.js"]);
  assert.equal(rollback["added-in-release.txt"], undefined);
  assert.equal(rollback["index.html"].toString().includes('id="positions"'), false);
  assert.equal(rollback["index.html"].toString().includes('updateViaCache:"none"'), true);
  assert.equal(git(path.join(tmp, "repo"), "diff", "--name-only", "--", "mobile/sw.js"), "");

  // User A is on the new release.
  await open();
  const releasePage = page;
  const releaseContext = context;

  // User B never installed the release and still has the legacy worker.
  context = await browser.newContext({serviceWorkers: "allow"});
  page = await context.newPage();
  const legacyContext = context;
  try {
    await seedLegacy();
    const legacyPage = page;

    // User C stopped on an intermediate fixed release.
    const middleContext = await browser.newContext({serviceWorkers: "allow"});
    try {
      context = middleContext;
      page = await context.newPage();
      deployed = changedRelease("mobile-pr34-v3");
      await open();
      assert.equal(await version(), "mobile-pr34-v3");
      await expectCached(deployed);
      const middlePage = page;

      deployed = rollback;
      context = releaseContext; page = releasePage;
      await page.goto(origin + BASE);
      assert.equal(await version(), ROLLBACK_BUILD);
      assert.equal(await page.locator("#positions").count(), 0);
      await expectCached(rollback);

      context = legacyContext; page = legacyPage;
      await migrate();
      assert.equal(await version(), ROLLBACK_BUILD);
      assert.deepEqual(await cacheNames(), ["qiyun-mobile-v2"]);

      context = middleContext; page = middlePage;
      await page.goto(origin + BASE);
      assert.equal(await version(), ROLLBACK_BUILD);
      await expectCached(rollback);
      await context.setOffline(true);
      await page.reload();
      assert.equal(await version(), ROLLBACK_BUILD);

      // Publish the next release before restoring connectivity. This makes
      // the native online event check the new server content, not the rollback.
      deployed = current;
      // User C has been backgrounded while the other isolated browser contexts
      // were exercised. Bring this real page to the foreground before reconnecting
      // so the browser delivers its native online event to the application's
      // listener (and does not defer visibility-gated update checks).
      // Observe a real browser visibility transition as an independent
      // recovery trigger. The application listener—not the test—must discover
      // and announce the release. No registration.update() or app internals.
      await page.evaluate(() => {
        window.__qiyunVisibleEvents = 0;
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "visible") window.__qiyunVisibleEvents += 1;
        });
      });
      const backgroundPage = await context.newPage();
      await backgroundPage.goto("about:blank");
      await backgroundPage.bringToFront();
      await page.waitForFunction(() => document.visibilityState === "hidden");
      await context.setOffline(false);
      await page.bringToFront();
      await page.waitForFunction(() => navigator.onLine === true);
      await page.waitForFunction(() => window.__qiyunVisibleEvents > 0);
      await page.locator("#update-notice").waitFor({state: "visible", timeout: 15000});
      await backgroundPage.close();
      await Promise.all([page.waitForNavigation(), page.click("#update-reload")]);
      await until(async () => (await version()) === CURRENT_BUILD, "rollback user receives later release");
      assert.equal(await version(), CURRENT_BUILD);
    } finally {
      await middleContext.close();
    }
  } finally {
    await legacyContext.close();
    context = releaseContext;
    page = releasePage;
  }
});

test("privacy: API, authenticated, and unknown requests are never cached", async () => {
  await open();
  await fetchText("./api/positions");
  await fetchText("./api/login", {method: "POST", body: "test"});
  await fetchText("./index.html?private=1", {headers: {Authorization: "Bearer test"}});
  await fetchText("./unknown.json");
  await until(async () => {
    const names = await page.evaluate(async () => {
      const paths = [];
      for (const name of await caches.keys()) {
        const cache = await caches.open(name);
        for (const request of await cache.keys()) paths.push(new URL(request.url).pathname);
      }
      return paths.sort();
    });
    return JSON.stringify(names) === JSON.stringify([BASE + "icon.svg", BASE + "index.html", BASE + "manifest.webmanifest"].sort());
  }, "only public shell assets cached");
  const all = await page.evaluate(async () => {
    const rows = [];
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      for (const request of await cache.keys()) {
        rows.push({url: request.url, text: await (await cache.match(request)).text()});
      }
    }
    return rows;
  });
  assert.deepEqual(all.map(row => new URL(row.url).pathname).sort(),
    [BASE + "icon.svg", BASE + "index.html", BASE + "manifest.webmanifest"].sort());
  assert.equal(all.some(row => row.text.includes('"account-data"')), false);
  await context.setOffline(true);
  assert.ok((await fetchText("./api/positions", {cache: "no-store"})).error, "API requests have no service-worker cached offline response");
});

test("offline without a saved shell: returns 503 instead of private or unrelated content", async () => {
  await open();
  await until(async () => page.evaluate(async () => {
    const cache = await caches.open("qiyun-mobile-v2");
    await cache.delete(new URL("./index.html", location.href).href);
    await cache.delete(new URL("./", location.href).href);
    return !(await cache.match(new URL("./index.html", location.href).href));
  }), "saved shell removed");
  await until(async () => page.evaluate(async () => {
    const cache = await caches.open("qiyun-mobile-v2");
    if (await cache.match(new URL("./index.html", location.href).href)) {
      await cache.delete(new URL("./index.html", location.href).href);
      await cache.delete(new URL("./", location.href).href);
      return false;
    }
    return true;
  }), "saved shell still absent");
  await context.setOffline(true);
  await until(async () => page.evaluate(async () => {
    const cache = await caches.open("qiyun-mobile-v2");
    await cache.delete(new URL("./index.html", location.href).href);
    await cache.delete(new URL("./", location.href).href);
    return !(await cache.match(new URL("./index.html", location.href).href));
  }), "saved shell absent after offline");
  const response = await page.goto(origin + BASE);
  assert.equal(response.status(), 503);
});

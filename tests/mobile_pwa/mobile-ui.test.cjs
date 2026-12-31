#!/usr/bin/env node
// Browser tests for Qiyun mobile UI: login resilience (F2), approvals disabled (F4), XSS escaping (F5).
// Runs in Chromium only; does not establish iPhone Safari compatibility.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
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
const MOBILE_HTML = fs.readFileSync(path.join(ROOT, "mobile", "index.html"));
const MOBILE_SW = fs.readFileSync(path.join(ROOT, "mobile", "sw.js"));
const MOBILE_MANIFEST = fs.readFileSync(path.join(ROOT, "mobile", "manifest.webmanifest"));
const MOBILE_ICON = fs.readFileSync(path.join(ROOT, "mobile", "icon.svg"));

let browser, server, origin, context, page;
let pageErrors = [];

before(async () => {
  const executablePath = process.env.CHROME_PATH ||
    (process.env.PWA_USE_BUNDLED_BROWSER === "1" ? undefined :
      (fs.existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : undefined));
  const args = process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : [];
  browser = await chromium.launch({headless: true, executablePath, args});
});

after(async () => {
  if (browser) await browser.close();
});

beforeEach(async () => {
  server = http.createServer((req, res) => {
    const p = new URL(req.url, "http://localhost").pathname;
    if (p === "/" || p === "/index.html") { res.writeHead(200, {"Content-Type": "text/html; charset=utf-8"}); res.end(MOBILE_HTML); return; }
    if (p === "/sw.js") { res.writeHead(200, {"Content-Type": "application/javascript; charset=utf-8"}); res.end(MOBILE_SW); return; }
    if (p === "/manifest.webmanifest") { res.writeHead(200, {"Content-Type": "application/manifest+json"}); res.end(MOBILE_MANIFEST); return; }
    if (p === "/icon.svg") { res.writeHead(200, {"Content-Type": "image/svg+xml"}); res.end(MOBILE_ICON); return; }
    res.writeHead(404); res.end("missing");
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  origin = "http://127.0.0.1:" + server.address().port;
  context = await browser.newContext({serviceWorkers: "block"});
  page = await context.newPage();
  page.on("pageerror", err => pageErrors.push(err.message));
  await throttleCpu();
});

afterEach(async () => {
  if (context) await context.close();
  if (server) {
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
  const errs = pageErrors;
  pageErrors = [];
  assert.deepEqual(errs, [], "unexpected page JavaScript errors");
});

const WORKER_URL = "https://mock-qiyun.workers.dev";
const MOCK_TOKEN = "a".repeat(64);
function stressEnabled() {
  return process.env.QIYUN_STRESS === "1";
}

async function stressPause() {
  if (!stressEnabled()) return;
  const delay = Math.floor(Math.random() * 450);
  if (delay) await new Promise(resolve => setTimeout(resolve, delay));
}

async function throttleCpu() {
  if (!stressEnabled()) return;
  const client = await context.newCDPSession(page);
  await client.send("Emulation.setCPUThrottlingRate", {rate: 4});
}

async function waitForPanels(predicate, arg) {
  await page.waitForFunction(predicate, arg);
}

async function openTab(name) {
  await page.click('.tabs button[data-tab="' + name + '"]');
}

async function panelText(id, tab) {
  if (tab) await openTab(tab);
  return page.locator("#" + id).innerText();
}

async function mockWorker(handlers) {
  const seen = [];
  await page.route(WORKER_URL + "/**", async route => {
    const req = route.request();
    const url = new URL(req.url());
    seen.push(req.method() + " " + url.pathname);
    await stressPause();
    const handler = handlers[url.pathname];
    if (!handler) {
      await route.fulfill({status: 404, contentType: "application/json", body: JSON.stringify({error: "not_found"})});
      return;
    }
    const resp = typeof handler === "function" ? handler(req) : handler;
    await route.fulfill({
      status: resp.status || 200,
      contentType: "application/json",
      body: JSON.stringify(resp.body || {})
    });
  });
  return seen;
}

test("F4: mobile approvals form and submission handler are disabled and absent in UI", async () => {
  await page.goto(origin + "/");
  await page.locator("#approvals-disabled").waitFor({state: "visible"});
  assert.equal(await page.locator("#approve").count(), 0);
  assert.equal(await page.locator("#approval-digest").count(), 0);
  assert.equal(await page.locator("#approver-id").count(), 0);
  assert.equal(await page.locator("#approvals-disabled").isVisible(), true);
  const text = await page.locator("#approvals-disabled").innerText();
  assert.ok(text.includes("已关闭"), "disabled notice should state approvals are disabled");
  assert.ok(text.includes("实盘权限保持关闭"), "disabled notice should confirm live remains off");
});

test("F2: login succeeds and stays logged in when new control panel endpoints return 404 (old backend)", async () => {
  const seen = await mockWorker({
    "/api/login": {status: 200, body: {ok: true, token: MOCK_TOKEN, expires_at: 9999999999}},
    "/api/overview": {status: 200, body: {connected: true, account_id: "paper-1", latest: {session_date: "2026-12-30", cash: 100000, market_value: 0, total_asset: 100000, positions: []}}},
    "/api/logout": {status: 200, body: {ok: true}}
  });
  await page.goto(origin + "/");
  await page.fill("#api-url", WORKER_URL);
  await page.fill("#api-password", "valid-test-password-123");
  await page.click("#login");

  await page.locator("#logout").waitFor({state: "visible"});
  const tabFor = {market: "market", positions: "account", cash: "account", risk: "account", strategies: "strategies", signals: "strategies", research: "strategies", reports: "strategies", orders: "trading", alerts: "trading", fills: "trading", notifications: "trading"};
  for (const id of ["positions", "orders", "alerts", "reports", "research", "market", "strategies", "signals", "risk", "cash", "fills", "notifications"]) {
    await openTab(tabFor[id]);
    await waitForPanels((panelId) => document.getElementById(panelId).innerText.includes("面板暂不可用"), id);
  }
  const statusText = await page.locator("#connect-status").innerText();
  assert.ok(statusText.includes("已连接 PAPER 只读后台"), "login status must remain connected: " + statusText);
  assert.equal(seen.includes("POST /api/logout"), false, "failed panels must not log the user out");
  assert.equal(seen.some(s => s.includes("/api/approvals")), false, "UI must never call /api/approvals");

  for (const id of ["positions", "orders", "alerts", "reports"]) {
    const text = await panelText(id, tabFor[id]);
    assert.ok(text.includes("面板暂不可用"), id + " should show visible error: " + text);
  }

  // Logout clears session and resets panels
  await page.click("#logout");
  await page.locator("#logout").waitFor({state: "hidden"});
  await openTab("account");
  await waitForPanels(() => document.getElementById("positions").innerText.includes("尚未读取持仓"));
  await openTab("trading");
  await waitForPanels(() => document.getElementById("orders").innerText.includes("尚未读取订单"));
  await openTab("market");
  await waitForPanels(() => document.getElementById("market").innerText.includes("尚未读取"));
  await openTab("account");
  assert.ok((await page.locator("#positions").innerText()).includes("尚未读取持仓"));
});

test("F2: partial panel failure isolates only the failing panel while healthy panels still render", async () => {
  await mockWorker({
    "/api/login": {status: 200, body: {ok: true, token: MOCK_TOKEN, expires_at: 9999999999}},
    "/api/overview": {status: 200, body: {connected: true, account_id: "paper-1", latest: {session_date: "2026-12-30", cash: 50000, market_value: 50000, total_asset: 100000, positions: [{code: "600519", quantity: 100}]}}},
    "/api/positions": {status: 200, body: {positions: [{code: "600519", quantity: 100}], live_permission: false}},
    "/api/orders": {status: 500, body: {error: "orders_unavailable"}},
    "/api/alerts": {status: 200, body: {alerts: [{message: "Risk check OK", severity: "INFO"}], live_permission: false}},
    "/api/reports": {status: 503, body: {error: "reports_maintenance"}}
  });
  await page.goto(origin + "/");
  await page.fill("#api-url", WORKER_URL);
  await page.fill("#api-password", "valid-test-password-123");
  await page.click("#login");

  await page.locator("#logout").waitFor({state: "visible"});
  await openTab("account");
  await waitForPanels(() => document.getElementById("positions").innerText.includes("600519"));
  await openTab("trading");
  await waitForPanels(() => document.getElementById("alerts").innerText.includes("Risk check OK")
    && document.getElementById("orders").innerText.includes("orders_unavailable"));
  await openTab("strategies");
  await waitForPanels(() => document.getElementById("reports").innerText.includes("reports_maintenance")
    && ["research", "strategies", "signals"].every((id) => document.getElementById(id).innerText.includes("面板暂不可用")));
  await openTab("market");
  await waitForPanels(() => document.getElementById("market").innerText.includes("面板暂不可用"));
  await openTab("account");
  await waitForPanels(() => ["risk", "cash"].every((id) => document.getElementById(id).innerText.includes("面板暂不可用")));
  await openTab("trading");
  await waitForPanels(() => ["fills", "notifications"].every((id) => document.getElementById(id).innerText.includes("面板暂不可用")));
  await openTab("account");
  assert.ok((await page.locator("#positions").innerText()).includes("600519"));
  await openTab("trading");
  assert.ok((await page.locator("#alerts").innerText()).includes("Risk check OK"));
  assert.ok((await page.locator("#orders").innerText()).includes("orders_unavailable"));
  await openTab("strategies");
  assert.ok((await page.locator("#reports").innerText()).includes("reports_maintenance"));
});

test("F5: malicious XSS payloads in all panel fields and errors are rendered as plain text with zero execution", async () => {
  const xss1 = '<img src=x onerror="window.__xss=1">';
  const xss2 = '<script>window.__xss=2<\/script>';
  const xss3 = '"><svg onload="window.__xss=3">';
  const xss4 = '<a href="javascript:window.__xss=4">click</a>';

  await mockWorker({
    "/api/login": {status: 200, body: {ok: true, token: MOCK_TOKEN, expires_at: 9999999999}},
    "/api/overview": {status: 200, body: {connected: true, account_id: "paper-xss", latest: {session_date: "2026-12-30", cash: 100000, market_value: 0, total_asset: 100000, positions: []}}},
    "/api/positions": {status: 200, body: {positions: [{code: xss1, quantity: xss3}], live_permission: false}},
    "/api/orders": {status: 200, body: {orders: [{code: xss2, side: xss1, status: xss3}], live_permission: false}},
    "/api/alerts": {status: 200, body: {alerts: [{message: xss3, severity: xss4}], live_permission: false}},
    "/api/reports": {status: 200, body: {reports: [{title: xss4}], live_permission: false}}
  });

  await page.goto(origin + "/");
  await page.fill("#api-url", WORKER_URL);
  await page.fill("#api-password", "valid-test-password-123");
  await page.click("#login");

  await openTab("account");
  await waitForPanels(() => document.getElementById("positions").innerText.includes("<img"));
  await openTab("trading");
  await waitForPanels(() => document.getElementById("orders").innerText.includes("<script>")
    && document.getElementById("alerts").innerText.includes("<svg"));
  await openTab("strategies");
  await waitForPanels(() => document.getElementById("reports").innerText.includes("<a href=")
    && ["research", "strategies", "signals"].every((id) => document.getElementById(id).innerText.includes("面板暂不可用")));
  const result = await page.evaluate(() => ({
    xss: window.__xss,
    injectedNodes: document.querySelectorAll("#positions img, #orders script, #alerts svg, #reports a, #positions svg, #orders img").length,
    positionsText: document.getElementById("positions").textContent,
    ordersText: document.getElementById("orders").textContent,
    alertsText: document.getElementById("alerts").textContent,
    reportsText: document.getElementById("reports").textContent
  }));

  assert.equal(result.xss, undefined, "XSS payload must never execute");
  assert.equal(result.injectedNodes, 0, "no HTML elements may be injected into panels");
  assert.ok(result.positionsText.includes(xss1), "payload should render literally as text");
  assert.ok(result.ordersText.includes(xss2), "script tag should render literally as text");
  assert.ok(result.alertsText.includes(xss3), "svg payload should render literally as text");
  assert.ok(result.reportsText.includes(xss4), "anchor payload should render literally as text");
});

test("dashboard renders labelled SIMULATED views for market, strategies, signals, risk, cash, fills and research", async () => {
  await mockWorker({
    "/api/login": {status: 200, body: {ok: true, token: MOCK_TOKEN, expires_at: 9999999999}},
    "/api/overview": {status: 200, body: {connected: true, account_id: "paper-1", latest: {session_date: "2026-12-31", cash: 98995, market_value: 1025, total_asset: 100020, positions: []}}},
    "/api/positions": {status: 200, body: {positions: [{code: "600000", quantity: 100}], live_permission: false}},
    "/api/orders": {status: 200, body: {orders: [{code: "600000", side: "buy", status: "FILLED"}], live_permission: false}},
    "/api/alerts": {status: 200, body: {alerts: [], live_permission: false}},
    "/api/reports": {status: 200, body: {reports: [{title: "SIMULATED/PAPER report"}], live_permission: false}},
    "/api/market": {status: 200, body: {quotes: [{code: "600000", price: 10.25, label: "SIMULATED/PAPER"}], live_permission: false}},
    "/api/strategies": {status: 200, body: {strategies: [
      {family: "multi_factor", capability: "genuine", label: "SIMULATED/PAPER"},
      {family: "statistical_arbitrage", capability: "LONG_ONLY_APPROXIMATION", label: "SIMULATED/PAPER"},
      {family: "machine_learning", capability: "genuine", label: "SIMULATED/PAPER"},
      {family: "trend_momentum", capability: "genuine", label: "SIMULATED/PAPER"},
      {family: "volatility", capability: "genuine", label: "SIMULATED/PAPER"},
      {family: "portfolio_optimization", capability: "genuine", label: "SIMULATED/PAPER"},
      {family: "market_microstructure", capability: "blocked_on_data", label: "SIMULATED/PAPER"},
      {family: "adaptive_reinforcement", capability: "approximation", label: "SIMULATED/PAPER"}
    ], live_permission: false}},
    "/api/signals": {status: 200, body: {signals: [{code: "600000", family: "trend_momentum", label: "SIMULATED/PAPER"}], live_permission: false}},
    "/api/risk": {status: 200, body: {risk: [{summary: "单票暴露", usage: "10%", limit: "25%", label: "SIMULATED/PAPER"}], live_permission: false}},
    "/api/cash": {status: 200, body: {cash: [{cash: 98995, market_value: 1025, label: "SIMULATED/PAPER"}], live_permission: false}},
    "/api/fills": {status: 200, body: {fills: [{code: "600000", side: "buy", quantity: 100, label: "SIMULATED/PAPER"}], live_permission: false}},
    "/api/research": {status: 200, body: {research: [{title: "SIMULATED/PAPER walk-forward", label: "SIMULATED/PAPER"}], live_permission: false}},
    "/api/notifications": {status: 200, body: {notifications: [{seq: 2, body: "SIMULATED/PAPER catch-up", label: "SIMULATED/PAPER"}], live_permission: false}}
  });
  await page.goto(origin + "/");
  assert.ok((await page.locator("#sim-banner").innerText()).includes("SIMULATED/PAPER"));
  await page.fill("#api-url", WORKER_URL);
  await page.fill("#api-password", "valid-test-password-123");
  await page.click("#login");
  await openTab("market");
  await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000"));
  await openTab("strategies");
  await page.waitForFunction(() => {
    const text = (id) => document.getElementById(id).innerText;
    return text("strategies").includes("multi_factor")
      && text("strategies").includes("statistical_arbitrage")
      && text("strategies").includes("market_microstructure")
      && text("strategies").includes("trend_momentum")
      && text("signals").includes("trend_momentum")
      && text("strategies").includes("machine_learning")
      && text("strategies").includes("volatility")
      && text("strategies").includes("portfolio_optimization")
      && text("strategies").includes("adaptive_reinforcement")
      && text("research").includes("walk-forward")
      && text("reports").includes("SIMULATED/PAPER report");
  });
  await openTab("account");
  await page.waitForFunction(() => document.getElementById("risk").innerText.includes("10%")
    && document.getElementById("risk").innerText.includes("25%")
    && document.getElementById("cash").innerText.includes("98,995.00")
    && document.getElementById("positions").innerText.includes("600000"));
  await openTab("trading");
  await page.waitForFunction(() => document.getElementById("fills").innerText.includes("600000")
    && document.getElementById("notifications").innerText.includes("seq 2")
    && document.getElementById("orders").innerText.includes("FILLED")
    && document.getElementById("alerts").innerText.includes("当前没有告警"));
  const seenText = [];
  for (const tab of ["market", "account", "strategies", "trading"]) {
    await openTab(tab);
    seenText.push(await page.locator("main").innerText());
  }
  const text = seenText.join("\n");
  for (const needle of ["600000", "multi_factor", "statistical_arbitrage", "market_microstructure", "trend_momentum", "10%", "25%", "98,995.00", "SIMULATED/PAPER", "seq 2", "walk-forward"]) {
    assert.ok(text.includes(needle), "dashboard missing " + needle);
  }
  await openTab("account");
  assert.ok((await page.locator("#risk").innerText()).includes("10%"), "risk panel missing usage 10%");
  assert.ok((await page.locator("#risk").innerText()).includes("25%"), "risk panel missing limit 25%");
  assert.equal(await page.locator("#approve").count(), 0);
});

test("unconnected dashboard stays labelled and does not invent account values", async () => {
  await page.goto(origin + "/");
  await openTab("market");
  await waitForPanels(() => document.getElementById("market").innerText.includes("SIMULATED 行情尚未读取")
    && document.getElementById("connect-status").innerText.includes("未连接"));
  await openTab("account");
  await waitForPanels(() => document.getElementById("positions").innerText.includes("尚未读取持仓"));
  const marketText = await (await openTab("market"), page.locator("main").innerText());
  const accountText = await (await openTab("account"), page.locator("main").innerText());
  assert.ok(marketText.includes("SIMULATED 行情尚未读取"));
  assert.ok(accountText.includes("尚未读取持仓"));
  assert.ok(accountText.includes("未连接"));
  assert.equal(marketText.includes("98995"), false);
  assert.equal(accountText.includes("98995"), false);
});

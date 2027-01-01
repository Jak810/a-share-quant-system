#!/usr/bin/env node
// Changes PAPER engine state and asserts the mobile UI shows those exact backend values.
"use strict";
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const {test, before, after} = require("node:test");

function loadPlaywright() {
  const candidates = [process.env.PLAYWRIGHT_MODULE, "playwright", "/tmp/pwa-tests/node_modules/playwright"].filter(Boolean);
  for (const candidate of candidates) {
    try { return require(candidate); } catch (error) {
      if (error.code !== "MODULE_NOT_FOUND") throw error;
    }
  }
  throw new Error("Playwright is required");
}
const {chromium} = loadPlaywright();
const ROOT = path.resolve(__dirname, "../..");
const PORT = 8795;
const STATE = "/tmp/qiyun-engine-dataflow";
const LOG = path.join(ROOT, "release", "logs", "ui-dataflow.txt");
const JSON_LOG = path.join(ROOT, "release", "logs", "ui-dataflow.json");
const evidence = [];
let server, browser, page;

function record(step, api, ui) {
  evidence.push({step, api, ui});
}

async function api(pathname, options = {}) {
  const login = await fetch("http://127.0.0.1:" + PORT + "/api/login", {
    method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({password: "local-demo-password"}),
  }).then((r) => r.json());
  const response = await fetch("http://127.0.0.1:" + PORT + pathname, {
    method: options.method || "GET",
    headers: {Authorization: "Bearer " + login.token, "content-type": "application/json"},
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await response.json();
  assert.equal(response.ok, true, pathname + " " + JSON.stringify(data));
  return data;
}

async function stepEngine() {
  return api("/api/test/step", {method: "POST", body: {}});
}

async function dashboard() {
  return api("/api/dashboard");
}

before(async () => {
  fs.rmSync(STATE, {recursive: true, force: true});
  fs.mkdirSync(path.join(ROOT, "release", "logs"), {recursive: true});
  server = spawn("python3", [path.join(ROOT, "scripts", "phase1_paper_server.py")], {
    env: {...process.env, QIYUN_DEMO_PORT: String(PORT), QIYUN_ENGINE_DIR: STATE, QIYUN_TEST_CONTROLS: "1", QIYUN_ENGINE_LOG: path.join(STATE, "engine.jsonl")},
    stdio: ["ignore", "pipe", "pipe"],
  });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("paper server did not start")), 10000);
    server.stdout.on("data", (chunk) => {
      if (String(chunk).includes("SIMULATED/PAPER engine")) { clearTimeout(timer); resolve(); }
    });
    server.stderr.on("data", (chunk) => process.stderr.write(chunk));
    server.on("exit", (code) => reject(new Error("paper server exited " + code)));
  });
  const executablePath = process.env.CHROME_PATH || (process.env.PWA_USE_BUNDLED_BROWSER === "1" ? undefined : (fs.existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : undefined));
  browser = await chromium.launch({headless: true, executablePath, args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : []});
  page = await browser.newPage({viewport: {width: 393, height: 852}});
});

after(async () => {
  const lines = ["PAPER engine to mobile UI data-flow evidence", "label SIMULATED/PAPER", "live_permission false", ""];
  for (const row of evidence) {
    lines.push("## " + row.step);
    lines.push("API " + JSON.stringify(row.api));
    lines.push("UI " + JSON.stringify(row.ui));
    lines.push("");
  }
  fs.writeFileSync(LOG, lines.join("\n"));
  fs.writeFileSync(JSON_LOG, JSON.stringify(evidence, null, 2));
  if (browser) await browser.close();
  if (server) server.kill("SIGTERM");
});

test("UI stays on loading until the engine dashboard arrives", async () => {
  await page.route("**/api/dashboard", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 700));
    try { await route.continue(); } catch (_) {}
  });
  await page.goto("http://127.0.0.1:" + PORT + "/");
  await page.fill("#api-url", "http://127.0.0.1:" + PORT);
  await page.fill("#api-password", "local-demo-password");
  const pending = page.click("#login");
  await page.waitForFunction(() => document.getElementById("load-state").textContent.includes("加载中"));
  const loading = await page.locator("#load-state").textContent();
  await pending;
  await page.unroute("**/api/dashboard");
  record("loading", {load_state: "加载中"}, {load_state: loading});
  assert.ok(loading.includes("加载中"));
});

test("new bars, fills, cancellations, exit retries and strategy status come from engine state", async () => {
  await stepEngine();
  let snap = await dashboard();
  await page.goto("http://127.0.0.1:" + PORT + "/");
  if (!(await page.locator("#logout").isVisible())) {
    await page.fill("#api-url", "http://127.0.0.1:" + PORT);
    await page.fill("#api-password", "local-demo-password");
    await page.click("#login");
  }
  await page.waitForFunction((step) => document.getElementById("engine-clock").textContent.includes("引擎步进 " + step), snap.step);
  const quote = snap.quotes.find((row) => row.code === "600000");
  const shownPrice = (value) => Number(value).toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 3});
  await page.click('.tabs button[data-tab="market"]');
  await page.waitForFunction((price) => document.getElementById("market").innerText.includes(price), shownPrice(quote.price));
  const marketText = await page.locator("#market").innerText();
  assert.ok(marketText.includes(shownPrice(quote.price)));
  assert.ok((await page.locator("#engine-clock").textContent()).includes(quote.exchange_timestamp));
  const barsBefore = snap.terminal.bars["600000"]["1m"].length;
  const closeBefore = snap.terminal.bars["600000"]["1m"].at(-1).close;
  record("initial-bar", {step: snap.step, price: quote.price, close: closeBefore, bars: barsBefore, ts: quote.exchange_timestamp}, {
    market: marketText, clock: await page.locator("#engine-clock").textContent(),
  });

  await stepEngine();
  snap = await dashboard();
  const nextQuote = snap.quotes.find((row) => row.code === "600000");
  assert.notEqual(nextQuote.price, quote.price);
  await page.waitForFunction((step) => document.getElementById("engine-clock").textContent.includes("引擎步进 " + step), snap.step, {timeout: 8000});
  await page.waitForFunction((price) => document.getElementById("market").innerText.includes(price), shownPrice(nextQuote.price));
  const closeAfter = snap.terminal.bars["600000"]["1m"].at(-1).close;
  assert.equal(closeAfter, nextQuote.price);
  record("new-bar", {step: snap.step, price: nextQuote.price, close: closeAfter, ts: nextQuote.exchange_timestamp}, {
    market: await page.locator("#market").innerText(), clock: await page.locator("#engine-clock").textContent(),
  });

  for (let i = 0; i < 16; i++) {
    snap = await dashboard();
    const statuses = new Set((snap.orders || []).map((row) => row.status));
    if (statuses.has("FILLED") && statuses.has("CANCELLED") && (snap.terminal.exit_retries || []).length && (snap.exits || []).length) break;
    await stepEngine();
  }
  snap = await dashboard();
  const filled = snap.orders.find((row) => row.status === "FILLED");
  const cancelled = snap.orders.find((row) => row.status === "CANCELLED");
  assert.ok(filled, "engine produced no fill");
  assert.ok(cancelled, "engine produced no cancellation");
  assert.ok((snap.exits || []).length, "engine produced no exit intent");
  assert.ok((snap.terminal.exit_retries || []).length, "engine produced no exit retry");
  await page.click('.tabs button[data-tab="trading"]');
  await page.waitForFunction((id) => document.getElementById("orders").innerText.includes(id), filled.order_id);
  const ordersText = await page.locator("#orders").innerText();
  assert.ok(ordersText.includes(filled.order_id));
  assert.ok(ordersText.includes("已成交"));
  assert.ok(ordersText.includes(cancelled.order_id));
  assert.ok(ordersText.includes("已撤销"));
  assert.equal(await page.locator('#orders .order[data-order-id="' + filled.order_id + '"]').count(), 1,
    "order card must expose a stable order identifier");
  const fillEvents = snap.terminal.order_timelines[filled.order_id] || [];
  assert.ok(fillEvents.some((row) => row.stage === "FILLED" || row.stage === "PARTIAL"));
  let timelineReady = false;
  for (let attempt = 0; attempt < 8 && !timelineReady; attempt++) {
    await page.evaluate((orderId) => {
      const item = [...document.querySelectorAll("#orders .item")].find((node) => (node.textContent || "").includes(orderId));
      if (item) item.click();
    }, filled.order_id);
    const stamp = String(fillEvents[0].created_at || "").match(/T(\d{2}:\d{2}:\d{2})/);
    timelineReady = await page.waitForFunction((value) => document.getElementById("order-timeline").innerText.includes(value), stamp ? stamp[1] : fillEvents[0].created_at, {timeout: 1500}).then(() => true).catch(() => false);
  }
  assert.equal(timelineReady, true, "filled order timeline missing backend timestamp");
  const timelineText = await page.locator("#order-timeline").innerText();
  // Labels as the page renders them (displayStage / statusLabel), not API codes.
  const stageLabel = {CREATED: "已创建", RISK_CHECK: "风控检查", SUBMITTED: "已提交", PARTIAL: "部分成交", FILLED: "全部成交", CANCELLED: "已撤销", REJECTED: "已拒绝"};
  assert.ok(timelineText.includes(stageLabel[fillEvents[0].stage]));
  const retry = snap.terminal.exit_retries[0];
  await page.waitForFunction((id) => document.getElementById("exit-retries").innerText.includes(id), retry.order_id);
  const retryText = await page.locator("#exit-retries").innerText();
  assert.ok(retryText.includes(retry.order_id));
  const retryLabel = {CREATED: "已创建", SUBMITTED: "已提交", PARTIAL: "部分成交", FILLED: "已成交", CANCELLED: "已撤销", REJECTED: "已拒绝", BLOCKED: "执行受阻"};
  assert.ok(retryText.includes(retryLabel[retry.status] || String(retry.status)));
  record("fill-cancel-retry", {
    filled: filled.order_id, cancelled: cancelled.order_id, retry: retry.order_id, retry_status: retry.status,
    fill_stage: fillEvents.map((row) => row.stage),
  }, {orders: ordersText, timeline: timelineText, retries: retryText});

  await page.click('.tabs button[data-tab="account"]');
  for (let i = 0; i < 12 && !(snap.terminal.positions || []).length; i++) {
    await stepEngine();
    snap = await dashboard();
  }
  let position = (snap.terminal.positions || [])[0];
  assert.ok(position, "engine has no position");
  await page.waitForFunction((code) => document.getElementById("positions").innerText.includes(code), position.code);
  snap = await dashboard();
  position = (snap.terminal.positions || []).find((row) => row.code === position.code) || (snap.terminal.positions || [])[0];
  assert.ok(position, "engine has no position");
  // The detail panel is filled on click only, so click again until the page has polled this quantity.
  await page.waitForFunction(({code, qty}) => {
    const item = [...document.querySelectorAll("#positions .item")].find((node) => (node.textContent || "").includes(code));
    if (item) item.click();
    return document.getElementById("position-detail").innerText.includes("数量 " + qty);
  }, {code: position.code, qty: position.quantity}, {polling: 250});
  const detail = await page.locator("#position-detail").innerText();
  assert.ok(detail.includes(String(position.quantity)));
  assert.ok(detail.includes(String(position.sellable)));
  const shownCost = Number(position.avg_cost).toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 3});
  assert.ok(detail.includes(shownCost), detail + " missing cost " + shownCost);
  const summary = await page.locator("#account-summary").innerText();
  assert.ok(summary.includes("净清算"));
  record("position", {code: position.code, quantity: position.quantity, sellable: position.sellable, avg_cost: position.avg_cost, cash: snap.cash}, {
    detail, summary, cash: await page.locator("#cash").innerText(),
  });
  const cashText = Number(snap.cash).toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  assert.ok((await page.locator("#cash").innerText()).includes(cashText));

  // An open detail panel must follow later polls without another click.
  const shown = (value) => Number(value).toLocaleString("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 3});
  const oldLast = position.last;
  await stepEngine();
  snap = await dashboard();
  const moved = snap.terminal.positions.find((row) => row.code === position.code);
  assert.ok(moved, "position closed before the refresh check");
  assert.notEqual(moved.last, oldLast);
  await page.waitForFunction((valueText) => document.getElementById("position-detail").innerText.includes(valueText), "现价 " + shown(moved.last), {timeout: 8000});

  const beforeStrategy = snap.strategies.find((row) => row.family === "trend_momentum");
  for (let i = 0; i < 8; i++) {
    await stepEngine();
    snap = await dashboard();
    const current = snap.strategies.find((row) => row.family === "trend_momentum");
    if (current && beforeStrategy && current.backtest !== beforeStrategy.backtest) break;
  }
  const strategy = snap.strategies.find((row) => row.family === "trend_momentum");
  assert.notEqual(strategy.backtest, beforeStrategy.backtest);
  await page.click('.tabs button[data-tab="strategies"]');
  const shownReturn = strategy.net_return == null ? "回测" : (Number(strategy.net_return) * 100).toFixed(2) + "%";
  await page.waitForFunction((text) => document.getElementById("strategies").innerText.includes(text), shownReturn);
  const strategyText = await page.locator("#strategies").innerText();
  const shownFamily = ({multi_factor:"多因子", statistical_arbitrage:"统计套利", machine_learning:"机器学习", trend_momentum:"趋势与动量", volatility:"波动率策略", portfolio_optimization:"投资组合优化", market_microstructure:"市场微观结构", adaptive_reinforcement:"自适应与强化学习"})[strategy.family] || strategy.family.replace(/_/g, " ");
  const shownStatus = ({genuine:"独立算法", approximation:"近似实现", blocked_on_data:"数据未接入"})[strategy.status] || strategy.status.replace(/_/g, " ");
  assert.ok(strategyText.includes(shownFamily));
  assert.ok(strategyText.includes(shownStatus));
  assert.equal(strategyText.includes(strategy.family), false);
  assert.ok(strategyText.includes(shownReturn));
  assert.equal(strategyText.includes("net_return="), false);
  assert.equal(strategyText.includes("重复订单ID"), false);
  assert.equal(strategyText.includes("订单标识已存在"), false);
  record("strategy-status", {family: strategy.family, status: strategy.status, signal: strategy.signal, backtest: strategy.backtest, rank: strategy.rank}, {
    strategies: strategyText,
  });
});

test("stale feed, reconnect, offline, backend 500 and malformed dashboard are shown without invented values", async () => {
  await page.goto("http://127.0.0.1:" + PORT + "/");
  if (!(await page.locator("#logout").isVisible())) {
    await page.fill("#api-url", "http://127.0.0.1:" + PORT);
    await page.fill("#api-password", "local-demo-password");
    await page.click("#login");
  }
  await api("/api/test/feed", {method: "POST", body: {connected: false}});
  await stepEngine();
  const stale = await dashboard();
  assert.equal(stale.freshness, "stale");
  await page.waitForFunction(() => document.getElementById("freshness").innerText.includes("stale"));
  assert.equal(await page.locator("#stale-banner").isVisible(), true);
  const stalePrice = stale.quotes.find((row) => row.code === "600000").price;
  await page.click('.tabs button[data-tab="market"]');
  const staleMarket = await page.locator("#market").innerText();
  assert.ok(staleMarket.includes(String(stalePrice)));
  record("stale", {freshness: stale.freshness, step: stale.step, price: stalePrice}, {
    freshness: await page.locator("#freshness").innerText(), market: staleMarket,
  });

  await api("/api/test/feed", {method: "POST", body: {connected: true}});
  await stepEngine();
  const fresh = await dashboard();
  assert.equal(fresh.freshness, "fresh");
  assert.ok(fresh.step > stale.step);
  await page.waitForFunction((step) => document.getElementById("engine-clock").textContent.includes("引擎步进 " + step), fresh.step);
  assert.equal(await page.locator("#stale-banner").isVisible(), false);
  record("reconnect-feed", {freshness: fresh.freshness, step: fresh.step}, {clock: await page.locator("#engine-clock").textContent()});

  await page.context().setOffline(true);
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  await page.waitForFunction(() => !document.getElementById("offline-banner").hidden);
  const offlineText = await page.locator("#offline-banner").innerText();
  assert.ok(offlineText.includes("离线"));
  record("offline", {navigator: "offline"}, {banner: offlineText, freshness: await page.locator("#freshness").innerText()});
  await page.context().setOffline(false);
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.waitForFunction(() => document.getElementById("reconnect-banner").hidden && document.getElementById("freshness").innerText.includes("fresh"));
  record("browser-reconnect", {freshness: "fresh"}, {freshness: await page.locator("#freshness").innerText()});

  await page.route("**/api/orders", (route) => route.fulfill({status: 500, contentType: "application/json", body: JSON.stringify({error: "orders_unavailable"})}));
  await page.click('.tabs button[data-tab="trading"]');
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.waitForFunction(() => document.getElementById("orders").innerText.includes("orders_unavailable"));
  const orderError = await page.locator("#orders").innerText();
  assert.ok(orderError.includes("面板暂不可用"));
  record("backend-500", {orders: "orders_unavailable"}, {orders: orderError});
  await page.unroute("**/api/orders");

  await page.route("**/api/dashboard", (route) => route.fulfill({status: 200, contentType: "application/json", body: "{"}));
  const beforeBad = await page.locator("#market").innerText();
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.waitForFunction(() => !document.getElementById("data-error").hidden);
  const badMarket = await page.locator("#market").innerText();
  assert.equal(badMarket.includes("999999"), false);
  assert.ok((await page.locator("#data-error").innerText()).includes("数据错误"));
  record("malformed-dashboard", {body: "{"}, {error: await page.locator("#data-error").innerText(), market: badMarket, previous: beforeBad});
  await page.unroute("**/api/dashboard");
});

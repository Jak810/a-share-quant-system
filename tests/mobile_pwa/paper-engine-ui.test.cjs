#!/usr/bin/env node
// Proves the mobile UI follows the local PAPER engine as backend state changes.
"use strict";
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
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
const PORT = 8799;
let server, browser, page;

before(async () => {
  require("node:fs").rmSync("/tmp/qiyun-engine-ui-test", {recursive: true, force: true});
  server = spawn("python3", [path.join(ROOT, "scripts", "phase1_paper_server.py")], {
    env: {...process.env, QIYUN_DEMO_PORT: String(PORT), QIYUN_ENGINE_DIR: "/tmp/qiyun-engine-ui-test"},
    stdio: ["ignore", "pipe", "pipe"],
  });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("paper server did not start")), 30000);
    server.stdout.on("data", (chunk) => {
      if (String(chunk).includes("SIMULATED/PAPER engine")) { clearTimeout(timer); resolve(); }
    });
    server.on("exit", (code) => reject(new Error("paper server exited " + code)));
  });
  const executablePath = process.env.CHROME_PATH || (process.env.PWA_USE_BUNDLED_BROWSER === "1" ? undefined : (require("node:fs").existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : undefined));
  browser = await chromium.launch({headless: true, executablePath, args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : []});
  page = await browser.newPage({viewport: {width: 393, height: 852}});
});

after(async () => {
  if (browser) await browser.close();
  if (server) server.kill("SIGTERM");
});

test("UI reflects PAPER engine updates without a manual refresh", async () => {
  await page.goto("http://127.0.0.1:" + PORT + "/");
  await page.fill("#api-url", "http://127.0.0.1:" + PORT);
  await page.fill("#api-password", "local-demo-password");
  await page.click("#login");
  await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000"));
  await page.click('.tabs button[data-tab="strategies"]');
  await page.waitForFunction(() => document.getElementById("strategies").innerText.includes("市场微观结构")
    && document.getElementById("freshness").innerText.includes("SIMULATED/PAPER"));
  const first = await page.locator("#freshness").innerText();
  assert.ok(first.includes("SIMULATED/PAPER"));
  assert.ok((await page.locator("#strategies").innerText()).includes("市场微观结构"));
  await page.click('.tabs button[data-tab="market"]');
  assert.ok((await page.locator("#kline").count()) === 1);
  await page.waitForFunction((previous) => document.getElementById("freshness").innerText !== previous, first, {timeout: 8000});
  const second = await page.locator("#freshness").innerText();
  assert.notEqual(second, first);
  await page.click('.tabs button[data-tab="trading"]');
  await page.waitForFunction(() => document.getElementById("orders").innerText.includes("600000") || document.getElementById("orders").innerText.includes("当前没有模拟订单") || document.getElementById("orders").innerText.length > 0);
  assert.ok((await page.locator("main").innerText()).includes("SIMULATED/PAPER"));
  await page.click('.tabs button[data-tab="market"]');
  await page.fill("#market-filter", "510300");
  const market = await page.locator("#market").innerText();
  assert.ok(market.includes("510300"));
  assert.equal(market.includes("600000"), false);
  await page.fill("#market-filter", "");
  await page.click('.tabs button[data-tab="strategies"]');
  const strategies = await page.locator("#strategies").innerText();
  for (const family of ["多因子", "统计套利", "机器学习", "趋势与动量", "波动率策略", "投资组合优化", "市场微观结构", "自适应与强化学习"]) {
    assert.ok(strategies.includes(family), "missing family " + family);
  }
  assert.ok(strategies.includes("数据未接入") || strategies.includes("仅做多近似"));
  assert.equal(strategies.includes("market_microstructure"), false);
  await page.click('.tabs button[data-tab="trading"]');
  await page.waitForFunction(() => {
    const text = document.getElementById("orders").innerText + document.getElementById("fills").innerText + document.getElementById("exits").innerText;
    return text.includes("已撤销") || text.includes("部分成交") || text.includes("已成交") || text.includes("exit-");
  }, null, {timeout: 20000});
  await page.context().setOffline(true);
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  await page.waitForFunction(() => !document.getElementById("offline-banner").hidden);
  await page.context().setOffline(false);
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.waitForFunction(() => document.getElementById("freshness").innerText.includes("fresh") || document.getElementById("market").innerText.includes("600000"));
});

test("terminal interactions read chart, position, risk, strategy and order state from the engine", async () => {
  await page.goto("http://127.0.0.1:" + PORT + "/");
  if (!(await page.locator("#logout").isVisible())) {
    await page.fill("#api-url", "http://127.0.0.1:" + PORT);
    await page.fill("#api-password", "local-demo-password");
    await page.click("#login");
  }
  await page.click('.tabs button[data-tab="account"]');
  await page.waitForFunction(() => document.getElementById("account-summary").innerText.includes("净清算"));
  const before = await page.evaluate(async () => {
    const login = await fetch("/api/login", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({password: "local-demo-password"})}).then((r) => r.json());
    return fetch("/api/dashboard", {headers: {Authorization: "Bearer " + login.token}}).then((r) => r.json());
  });
  assert.equal(before.live_permission, false);
  assert.ok(before.terminal.bars["600000"]["1m"].length > 0);
  const summary = await page.locator("#account-summary").innerText();
  assert.ok(summary.includes("净清算"));
  assert.ok(/[0-9]/.test(summary));
  assert.ok(summary.includes("当日盈亏"));
  await page.click('.tabs button[data-tab="market"]');
  await page.click('[data-timeframe="5m"]');
  assert.equal(await page.locator('[data-timeframe="5m"]').getAttribute("aria-pressed"), "true");
  const five = before.terminal.bars["600000"]["5m"];
  assert.ok(five.length > 0);
  await page.click("#chart-zoom-in");
  const canvas = page.locator("#kline");
  const box = await canvas.boundingBox();
  await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.4);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
  await page.mouse.up();
  await canvas.hover({position: {x: Math.floor(box.width * 0.5), y: Math.floor(box.height * 0.4)}});
  await page.waitForFunction(() => document.getElementById("chart-readout").innerText.includes("十字光标") && document.getElementById("chart-readout").innerText.includes("收"));
  const readout = await page.locator("#chart-readout").innerText();
  assert.ok(readout.includes("5m"));
  const closeMatch = readout.match(/收 ([0-9.]+)/);
  assert.ok(closeMatch, "crosshair missing close");
  assert.ok(five.some((bar) => Math.abs(Number(bar.close) - Number(closeMatch[1])) < 0.011));
  await page.click('.tabs button[data-tab="account"]');
  await page.waitForFunction(() => document.getElementById("positions").innerText.includes("600000") || document.getElementById("positions").innerText.includes("510300"));
  const positionCode = (await page.locator("#positions").innerText()).includes("600000") ? "600000" : "510300";
  await page.evaluate((code) => {
    const item = [...document.querySelectorAll("#positions .item")].find((node) => (node.textContent || "").includes(code));
    if (item) item.click();
  }, positionCode);
  await page.waitForFunction((code) => document.getElementById("position-detail").innerText.includes(code) && document.getElementById("position-detail").innerText.includes("可卖"), positionCode);
  let detail = "";
  let held = null;
  for (let attempt = 0; attempt < 8; attempt++) {
    await page.evaluate((code) => {
      const item = [...document.querySelectorAll("#positions .item")].find((node) => (node.textContent || "").includes(code));
      if (item) item.click();
    }, positionCode);
    detail = await page.locator("#position-detail").innerText();
    const positionSnap = await page.evaluate(async () => {
      const login = await fetch("/api/login", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({password: "local-demo-password"})}).then((r) => r.json());
      return fetch("/api/dashboard", {headers: {Authorization: "Bearer " + login.token}}).then((r) => r.json());
    });
    held = positionSnap.terminal.positions.find((row) => row.code === positionCode);
    if (held && detail.includes(String(held.quantity)) && detail.includes(String(held.sellable))) break;
    await page.waitForTimeout(250);
  }
  assert.ok(held, "backend position missing");
  assert.ok(detail.includes(String(held.quantity)), detail + " missing quantity " + held.quantity);
  assert.ok(detail.includes(String(held.sellable)), detail + " missing sellable " + held.sellable);
  assert.ok((await page.locator("#risk-gauges").innerText()).includes("风险预算"));
  assert.ok((await page.locator("#allocation").innerText()).length > 0);
  await page.click('.tabs button[data-tab="strategies"]');
  await page.click('[data-strategy-filter="blocked"]');
  const blocked = await page.locator("#strategies").innerText();
  assert.ok(blocked.includes("市场微观结构"));
  assert.equal(blocked.includes("趋势与动量"), false);
  await page.click('[data-strategy-filter="all"]');
  await page.evaluate(() => {
    const item = document.querySelector("#strategies .item");
    if (item) item.click();
  });
  const strategyDetail = await page.locator("#strategy-detail").innerText();
  assert.ok(strategyDetail.includes("SIMULATED/PAPER"));
  assert.ok(strategyDetail.includes("回测"));
  assert.equal((await page.locator("#strategies").innerText()).includes("重复订单ID"), false);
  const strategySnap = await page.evaluate(async () => {
    const login = await fetch("/api/login", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({password: "local-demo-password"})}).then((r) => r.json());
    return fetch("/api/dashboard", {headers: {Authorization: "Bearer " + login.token}}).then((r) => r.json());
  });
  const familyLabels = {multi_factor:"多因子", statistical_arbitrage:"统计套利", machine_learning:"机器学习", trend_momentum:"趋势与动量", volatility:"波动率策略", portfolio_optimization:"投资组合优化", market_microstructure:"市场微观结构", adaptive_reinforcement:"自适应与强化学习"};
  const ranked = strategySnap.strategies.find((row) => strategyDetail.includes(familyLabels[row.family] || row.family.replace(/_/g, " ")));
  assert.ok(ranked, "strategy detail is not from backend");
  assert.ok(strategyDetail.includes("回测"));
  await page.click('.tabs button[data-tab="trading"]');
  await page.waitForFunction(() => document.getElementById("orders").innerText.includes("ord-"));
  await page.click('[data-order-filter="FILLED"]');
  const filledOnly = await page.locator("#orders").innerText();
  if (before.orders.some((row) => row.status === "FILLED")) assert.ok(filledOnly.includes("已成交"));
  await page.click('[data-order-filter="all"]');
  const latest = await page.evaluate(async () => {
    const login = await fetch("/api/login", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({password: "local-demo-password"})}).then((r) => r.json());
    return fetch("/api/dashboard", {headers: {Authorization: "Bearer " + login.token}}).then((r) => r.json());
  });
  await page.waitForFunction((orderId) => document.getElementById("orders").innerText.includes(orderId), latest.orders[0].order_id);
  let timelineReady = false;
  for (let attempt = 0; attempt < 10 && !timelineReady; attempt++) {
    await page.evaluate((orderId) => {
      const item = [...document.querySelectorAll("#orders .item")].find((node) => (node.textContent || "").includes(orderId));
      if (item) item.click();
    }, latest.orders[0].order_id);
    timelineReady = await page.waitForFunction(() => document.getElementById("order-timeline").innerText.includes("风控检查") || document.getElementById("order-timeline").innerText.includes("已创建"), null, {timeout: 1500}).then(() => true).catch(() => false);
  }
  assert.equal(timelineReady, true, "order timeline did not render backend events");
  const timeline = await page.locator("#order-timeline").innerText();
  assert.ok(["已创建", "已提交", "全部成交", "已撤销", "已拒绝"].some((label) => timeline.includes(label)));
  const clickedText = await page.evaluate((orderId) => {
    const item = [...document.querySelectorAll("#orders .item")].find((node) => (node.textContent || "").includes(orderId));
    return item ? item.textContent : "";
  }, latest.orders[0].order_id);
  const clicked = latest.orders.find((row) => row.order_id && clickedText.includes(row.order_id));
  assert.ok(clicked, "clicked order is not in backend orders");
  const events = (latest.terminal.order_timelines || {})[clicked.order_id] || [];
  assert.ok(events.length > 0, "backend timeline missing for " + clicked.order_id);
  const stageLabels = {CREATED:"已创建", RISK_CHECK:"风控检查", SUBMITTED:"已提交", PARTIAL:"部分成交", FILLED:"全部成交", CANCELLED:"已撤销", REJECTED:"已拒绝", BLOCKED:"执行受阻"};
  assert.ok(timeline.includes(stageLabels[events[0].stage] || events[0].stage.replace(/_/g, " ")));
  const eventClock = String(events[0].created_at || "").match(/T(\d{2}:\d{2}:\d{2})/);
  assert.ok(timeline.includes(eventClock ? eventClock[1] : events[0].created_at));
  await page.click('.tabs button[data-tab="market"]');
  await page.fill("#market-filter", "510300");
  assert.ok((await page.locator("#market").innerText()).includes("510300"));
  assert.equal(before.live_permission, false);
});

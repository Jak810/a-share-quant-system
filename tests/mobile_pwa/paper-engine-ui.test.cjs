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
  server = spawn("python3", [path.join(ROOT, "scripts", "phase1_paper_server.py")], {
    env: {...process.env, QIYUN_DEMO_PORT: String(PORT), QIYUN_ENGINE_DIR: "/tmp/qiyun-engine-ui-test"},
    stdio: ["ignore", "pipe", "pipe"],
  });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("paper server did not start")), 10000);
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
  await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000")
    && document.getElementById("strategies").innerText.includes("market_microstructure"));
  const first = await page.locator("#freshness").innerText();
  assert.ok(first.includes("SIMULATED/PAPER"));
  assert.ok((await page.locator("#strategies").innerText()).includes("market_microstructure"));
  assert.ok((await page.locator("#kline").count()) === 1);
  await page.waitForFunction((previous) => document.getElementById("freshness").innerText !== previous, first, {timeout: 8000});
  const second = await page.locator("#freshness").innerText();
  assert.notEqual(second, first);
  await page.click('.tabs button[data-tab="trading"]');
  await page.waitForFunction(() => document.getElementById("orders").innerText.includes("600000") || document.getElementById("orders").innerText.includes("当前没有模拟订单") || document.getElementById("orders").innerText.length > 0);
  assert.ok((await page.locator("main").innerText()).includes("SIMULATED/PAPER"));
  await page.fill("#market-filter", "510300");
  const market = await page.locator("#market").innerText();
  assert.ok(market.includes("510300"));
  await page.click('.tabs button[data-tab="strategies"]');
  const strategies = await page.locator("#strategies").innerText();
  for (const family of ["multi_factor", "statistical_arbitrage", "machine_learning", "trend_momentum", "volatility", "portfolio_optimization", "market_microstructure", "adaptive_reinforcement"]) {
    assert.ok(strategies.includes(family), "missing family " + family);
  }
  assert.ok(strategies.includes("blocked") || strategies.includes("LONG_ONLY"));
  await page.waitForFunction(() => {
    const text = document.getElementById("orders").innerText + document.getElementById("fills").innerText + document.getElementById("exits").innerText;
    return text.includes("CANCELLED") || text.includes("PARTIAL") || text.includes("FILLED") || text.includes("exit-");
  }, null, {timeout: 20000});
  await page.context().setOffline(true);
  await page.evaluate(() => window.dispatchEvent(new Event("offline")));
  await page.waitForFunction(() => !document.getElementById("offline-banner").hidden);
  await page.context().setOffline(false);
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await page.waitForFunction(() => document.getElementById("freshness").innerText.includes("fresh") || document.getElementById("market").innerText.includes("600000"));
});

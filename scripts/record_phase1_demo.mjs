#!/usr/bin/env node
// Reproduce the Phase 1 iPhone-viewport demo against the local PAPER backend.
// Start first: QIYUN_DEMO_PORT=8788 node scripts/phase1_local_demo.mjs
import fs from "node:fs";
import {createRequire} from "node:module";

const require = createRequire(import.meta.url);
function loadPlaywright() {
  const candidates = [
    process.env.PLAYWRIGHT_MODULE,
    "playwright",
    "/tmp/pwa-tests/node_modules/playwright",
  ].filter(Boolean);
  for (const candidate of candidates) {
    try { return require(candidate); } catch (error) {
      if (error.code !== "MODULE_NOT_FOUND") throw error;
    }
  }
  throw new Error("Playwright is required. Install playwright or set PLAYWRIGHT_MODULE.");
}
const {chromium} = loadPlaywright();

const outDir = process.env.QIYUN_DEMO_OUT || "/opt/cursor/artifacts";
fs.mkdirSync(outDir, {recursive: true});
const browser = await chromium.launch({
  headless: true,
  args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : [],
});
const context = await browser.newContext({
  viewport: {width: 393, height: 852},
  recordVideo: {dir: outDir, size: {width: 393, height: 852}},
});
const page = await context.newPage();

async function setCaption(text) {
  await page.evaluate((caption) => {
    let node = document.getElementById("demo-caption");
    if (!node) {
      node = document.createElement("div");
      node.id = "demo-caption";
      node.style.cssText = "position:fixed;left:8px;right:8px;bottom:8px;z-index:9999;background:#101827f2;color:#f3c879;border:1px solid #735b30;border-radius:10px;padding:8px 10px;font:12px/1.4 sans-serif";
      document.body.appendChild(node);
    }
    node.textContent = caption;
  }, text);
}

async function hold(caption, ms) {
  const started = Date.now();
  while (Date.now() - started < ms) {
    const left = Math.max(0, Math.ceil((ms - (Date.now() - started)) / 1000));
    await setCaption(caption + " · " + left + "s · SIMULATED/PAPER");
    await page.waitForTimeout(400);
  }
}

async function smoothScrollTo(selector) {
  await page.evaluate(async (sel) => {
    const el = document.querySelector(sel);
    if (!el) throw new Error("missing " + sel);
    const target = Math.max(0, el.getBoundingClientRect().top + window.scrollY - 16);
    const start = window.scrollY;
    const distance = target - start;
    const steps = Math.max(10, Math.round(Math.abs(distance) / 22));
    for (let i = 1; i <= steps; i += 1) {
      window.scrollTo(0, start + distance * (i / steps));
      await new Promise((resolve) => setTimeout(resolve, 35));
    }
  }, selector);
}

async function show(selector, caption, ms) {
  await setCaption(caption + " · SIMULATED/PAPER");
  await smoothScrollTo(selector);
  await hold(caption, ms);
}

await page.goto("http://127.0.0.1:8788/index.html", {waitUntil: "networkidle"});
await setCaption("未连接看板 · SIMULATED/PAPER");
await hold("未连接看板", 3500);
await page.fill("#api-url", "http://127.0.0.1:8788");
await page.fill("#api-password", "local-demo-password");
await hold("登录模拟后台", 2500);
await page.click("#login");
await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000")
  && document.getElementById("strategies").innerText.includes("adaptive_reinforcement")
  && document.getElementById("risk").innerText.includes("10%")
  && document.getElementById("notifications").innerText.includes("seq 2"));
await show("#account-values", "模拟账户概览", 4000);
await show("#market", "模拟行情", 4000);
await show("#strategies", "八个策略族与能力标签", 5000);
await show("#signals", "模拟信号", 3500);
await show("#risk", "风险用量与上限", 4000);
await show("#research", "模拟研究", 3500);
await show("#cash", "模拟现金", 3500);
await show("#fills", "模拟成交", 3500);
await show("#notifications", "信号历史与 after_seq 补拉", 4000);
await show("#positions", "模拟持仓", 3500);
await show("#orders", "模拟订单", 3500);

await context.setOffline(true);
await page.evaluate(() => window.dispatchEvent(new Event("offline")));
await show("#offline-banner", "模拟离线 / SIMULATED offline", 5000);
const offline = await page.locator("#offline-banner").innerText();
if (!offline.includes("离线状态")) throw new Error(offline);

await context.setOffline(false);
await page.evaluate(() => window.dispatchEvent(new Event("online")));
await page.route("**/api/orders", (route) => route.fulfill({
  status: 503,
  contentType: "application/json",
  body: JSON.stringify({error: "orders_unavailable"}),
}));
await page.evaluate(() => {
  document.getElementById("api-password").value = "local-demo-password";
  document.getElementById("login").click();
});
await page.waitForFunction(() => document.getElementById("orders").innerText.includes("orders_unavailable"));
await show("#orders", "模拟错误 / SIMULATED error", 5000);
const orders = await page.locator("#orders").innerText();
if (!orders.includes("orders_unavailable")) throw new Error(orders);

const video = page.video();
await context.close();
await browser.close();
const recorded = await video.path();
fs.copyFileSync(recorded, `${outDir}/phase1-mobile-demo.webm`);
console.log(recorded);

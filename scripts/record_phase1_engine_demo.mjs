#!/usr/bin/env node
// Record the live PAPER engine UI. Chromium at an iPhone viewport, not a real iPhone.
import fs from "node:fs";
import {createRequire} from "node:module";

const require = createRequire(import.meta.url);
function loadPlaywright() {
  for (const candidate of [process.env.PLAYWRIGHT_MODULE, "playwright", "/tmp/pwa-tests/node_modules/playwright"].filter(Boolean)) {
    try { return require(candidate); } catch (error) {
      if (error.code !== "MODULE_NOT_FOUND") throw error;
    }
  }
  throw new Error("Playwright is required");
}
const {chromium} = loadPlaywright();
const port = process.env.QIYUN_DEMO_PORT || "8788";
const outDir = process.env.QIYUN_DEMO_OUT || "/opt/cursor/artifacts";
fs.mkdirSync(outDir, {recursive: true});
const browser = await chromium.launch({headless: true, args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : []});
const context = await browser.newContext({viewport: {width: 393, height: 852}, recordVideo: {dir: outDir, size: {width: 393, height: 852}}});
const page = await context.newPage();

async function caption(text) {
  await page.evaluate((value) => {
    let node = document.getElementById("demo-caption");
    if (!node) {
      node = document.createElement("div");
      node.id = "demo-caption";
      node.style.cssText = "position:fixed;left:8px;right:8px;bottom:8px;z-index:9999;background:#101827f2;color:#f3c879;padding:8px 10px;border-radius:10px;font:12px sans-serif";
      document.body.appendChild(node);
    }
    node.textContent = value;
  }, text);
}
async function hold(text, ms) {
  const start = Date.now();
  while (Date.now() - start < ms) {
    await caption(text + " · SIMULATED/PAPER");
    await page.waitForTimeout(400);
  }
}
async function scrollTo(selector) {
  await page.locator(selector).scrollIntoViewIfNeeded();
}

await page.goto(`http://127.0.0.1:${port}/`, {waitUntil: "networkidle"});
await hold("未连接", 4000);
await page.fill("#api-url", `http://127.0.0.1:${port}`);
await page.fill("#api-password", "local-demo-password");
await page.click("#login");
await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000"));
await scrollTo("#module-market");
await hold("行情与K线", 6000);
const first = await page.locator("#freshness").innerText();
await page.waitForFunction((previous) => document.getElementById("freshness").innerText !== previous, first, {timeout: 8000});
await hold("行情已自动更新", 3000);
await page.click('.tabs button[data-tab="account"]');
await hold("账户风险与净值曲线", 6000);
await page.click('.tabs button[data-tab="strategies"]');
await hold("八个策略族", 6000);
await page.click('.tabs button[data-tab="trading"]');
await page.locator("#exits").scrollIntoViewIfNeeded();
await hold("退出意图", 4000);
await page.locator("#orders").scrollIntoViewIfNeeded();
await hold("订单、成交与退出", 5000);
await page.waitForFunction(() => {
  const text = document.getElementById("orders").innerText + document.getElementById("fills").innerText;
  return text.includes("PARTIAL") || text.includes("CANCELLED") || text.includes("FILLED") || text.includes("REJECTED");
}, null, {timeout: 15000});
await hold("PAPER 订单状态变化", 4000);
await page.locator("#alerts").scrollIntoViewIfNeeded();
await hold("告警与通知", 4000);
await page.locator("#notifications").scrollIntoViewIfNeeded();
await hold("通知历史", 3000);
await context.setOffline(true);
await page.evaluate(() => window.dispatchEvent(new Event("offline")));
await scrollTo("#offline-banner");
await hold("模拟离线 / SIMULATED offline", 4000);
await context.setOffline(false);
await page.evaluate(() => window.dispatchEvent(new Event("online")));
await page.waitForFunction(() => document.getElementById("freshness").innerText.includes("fresh") || document.getElementById("market").innerText.includes("600000"));
await hold("恢复连接", 5000);
const video = page.video();
await context.close();
await browser.close();
fs.copyFileSync(await video.path(), `${outDir}/phase1-engine-demo.webm`);
console.log(await video.path());

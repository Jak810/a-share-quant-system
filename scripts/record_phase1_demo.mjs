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
const browser = await chromium.launch({headless: true, args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : []});
const context = await browser.newContext({
  viewport: {width: 393, height: 852},
  recordVideo: {dir: outDir, size: {width: 393, height: 852}},
});
const page = await context.newPage();

async function pause(ms) {
  await page.waitForTimeout(ms);
}

async function show(id, ms) {
  await page.locator("#" + id).scrollIntoViewIfNeeded();
  await pause(ms);
}

await page.goto("http://127.0.0.1:8788/index.html", {waitUntil: "networkidle"});
await pause(4000);
await page.fill("#api-url", "http://127.0.0.1:8788");
await page.fill("#api-password", "local-demo-password");
await pause(1500);
await page.click("#login");
await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000")
  && document.getElementById("strategies").innerText.includes("adaptive_reinforcement")
  && document.getElementById("risk").innerText.includes("10%")
  && document.getElementById("notifications").innerText.includes("seq 2"));
await page.locator("#account-values").scrollIntoViewIfNeeded();
await pause(5000);
await show("market", 5000);
await show("strategies", 8000);
await show("signals", 4500);
await show("notifications", 5000);
await show("risk", 5000);
await show("cash", 4000);
await show("fills", 4000);
await show("positions", 3500);
await show("orders", 3500);
await show("research", 4500);
await context.setOffline(true);
await page.evaluate(() => window.dispatchEvent(new Event("offline")));
await page.locator("#offline-banner").scrollIntoViewIfNeeded();
await pause(6000);
const offline = await page.locator("#offline-banner").innerText();
if (!offline.includes("离线状态")) throw new Error(offline);
await context.setOffline(false);
await page.evaluate(() => window.dispatchEvent(new Event("online")));
await page.route("**/api/orders", (route) => route.fulfill({
  status: 503,
  contentType: "application/json",
  body: JSON.stringify({error: "orders_unavailable"}),
}));
await page.goto("http://127.0.0.1:8788/index.html", {waitUntil: "networkidle"});
await page.fill("#api-url", "http://127.0.0.1:8788");
await page.fill("#api-password", "local-demo-password");
await page.click("#login");
await page.waitForFunction(() => document.getElementById("orders").innerText.includes("orders_unavailable"));
await show("orders", 6000);
const video = page.video();
await context.close();
await browser.close();
const recorded = await video.path();
fs.copyFileSync(recorded, `${outDir}/phase1-mobile-demo.webm`);
console.log(recorded);

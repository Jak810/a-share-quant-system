#!/usr/bin/env node
// Reproduce the Phase 1 iPhone-viewport demo against the local PAPER backend.
// Start first: QIYUN_DEMO_PORT=8788 node scripts/phase1_local_demo.mjs
import { chromium } from "playwright";
import fs from "node:fs";

const outDir = process.env.QIYUN_DEMO_OUT || "/opt/cursor/artifacts";
fs.mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 393, height: 852 },
  recordVideo: { dir: outDir, size: { width: 393, height: 852 } },
});
const page = await context.newPage();
await page.goto("http://127.0.0.1:8788/index.html", { waitUntil: "networkidle" });
await page.fill("#api-url", "http://127.0.0.1:8788");
await page.fill("#api-password", "local-demo-password");
await page.click("#login");
await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000"));
for (const id of ["market", "strategies", "signals", "risk", "research", "cash", "fills", "notifications", "positions", "orders"]) {
  await page.locator("#" + id).scrollIntoViewIfNeeded();
  await page.waitForTimeout(400);
}
await context.setOffline(true);
await page.evaluate(() => window.dispatchEvent(new Event("offline")));
await page.locator("#offline-banner").scrollIntoViewIfNeeded();
await page.waitForTimeout(800);
await context.setOffline(false);
await page.route("**/api/orders", (route) => route.fulfill({
  status: 503,
  contentType: "application/json",
  body: JSON.stringify({ error: "orders_unavailable" }),
}));
await page.goto("http://127.0.0.1:8788/index.html", { waitUntil: "networkidle" });
await page.fill("#api-url", "http://127.0.0.1:8788");
await page.fill("#api-password", "local-demo-password");
await page.click("#login");
await page.waitForFunction(() => document.getElementById("orders").innerText.includes("orders_unavailable"));
await page.locator("#orders").scrollIntoViewIfNeeded();
await page.waitForTimeout(800);
const video = page.video();
await context.close();
await browser.close();
const recorded = await video.path();
fs.copyFileSync(recorded, `${outDir}/phase1-mobile-demo.webm`);
console.log(recorded);

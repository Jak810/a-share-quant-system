#!/usr/bin/env node
// Record the live PAPER terminal. Chromium at an iPhone viewport, not a real iPhone.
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
const shotDir = process.env.QIYUN_SCREENSHOT_OUT || outDir;
fs.mkdirSync(outDir, {recursive: true});
fs.mkdirSync(shotDir, {recursive: true});
const browser = await chromium.launch({headless: true, args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : []});
const context = await browser.newContext({viewport: {width: 393, height: 852}, recordVideo: {dir: outDir, size: {width: 393, height: 852}}});
const page = await context.newPage();

async function caption(text) {
  await page.evaluate((value) => {
    let node = document.getElementById("demo-caption");
    if (!node) {
      node = document.createElement("div");
      node.id = "demo-caption";
      node.style.cssText = "position:fixed;left:8px;right:8px;bottom:64px;z-index:9999;background:#101827f2;color:#f3c879;padding:8px 10px;border-radius:10px;font:12px sans-serif";
      document.body.appendChild(node);
    }
    const fresh = document.getElementById("freshness");
    const clock = document.getElementById("engine-clock");
    node.textContent = value + " · " + new Date().toISOString() + (clock ? " · " + clock.textContent : "") + (fresh ? " · " + fresh.textContent : "");
  }, text);
}
async function hold(text, ms) {
  const start = Date.now();
  while (Date.now() - start < ms) {
    await caption(text + " · SIMULATED/PAPER");
    await page.waitForTimeout(400);
  }
}
async function shot(name) {
  await page.evaluate(() => {
    const node = document.getElementById("demo-caption");
    if (node) node.hidden = true;
  });
  await page.screenshot({path: `${shotDir}/${name}.png`});
  await page.evaluate(() => {
    const node = document.getElementById("demo-caption");
    if (node) node.hidden = false;
  });
}
const samples = [];
async function sample(label) {
  const snap = await page.evaluate(async () => {
    const login = await fetch("/api/login", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({password: "local-demo-password"})}).then((r) => r.json());
    return fetch("/api/dashboard", {headers: {Authorization: "Bearer " + login.token}}).then((r) => r.json());
  });
  const quote = (snap.quotes || [])[0] || {};
  samples.push({
    wall: new Date().toISOString(),
    label,
    step: snap.step,
    freshness: snap.freshness,
    quote_ts: quote.exchange_timestamp,
    quote_price: quote.price,
    order_id: snap.orders && snap.orders[0] && snap.orders[0].order_id,
    order_status: snap.orders && snap.orders[0] && snap.orders[0].status,
    live_permission: snap.live_permission,
  });
}

await page.goto(`http://127.0.0.1:${port}/`, {waitUntil: "networkidle"});
await hold("未连接", 6000);
await page.fill("#api-url", `http://127.0.0.1:${port}`);
await page.fill("#api-password", "local-demo-password");
await page.click("#login");
await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000"));
await page.locator("#module-market").scrollIntoViewIfNeeded();
await sample("market");
await hold("行情与K线", 6000);
await shot("market_quotes");
const first = await page.locator("#engine-clock").innerText();
await page.waitForFunction((previous) => document.getElementById("engine-clock").innerText !== previous, first, {timeout: 30000});
await sample("quote-update");
await hold("行情已自动更新", 4000);
await page.click('[data-timeframe="5m"]');
await hold("切换5分钟K线", 5000);
await page.click("#chart-zoom-in");
await hold("放大K线", 4000);
const box = await page.locator("#kline").boundingBox();
await page.mouse.move(box.x + box.width * 0.7, box.y + 40);
await page.mouse.down();
await page.mouse.move(box.x + box.width * 0.3, box.y + 40, {steps: 12});
await page.mouse.up();
await hold("拖动滚动K线", 4000);
await page.mouse.move(box.x + box.width * 0.55, box.y + 50);
await page.locator("#chart-readout").scrollIntoViewIfNeeded();
await hold("十字光标与OHLCV", 5000);
await shot("chart_crosshair");
await page.click('[data-timeframe="1D"]');
await hold("日线", 4000);
await page.click('[data-timeframe="1m"]');
await page.click('.tabs button[data-tab="account"]');
await sample("account");
await hold("账户与风险", 6000);
await shot("account_summary");
await page.locator("#risk-gauges").scrollIntoViewIfNeeded();
await hold("风险预算与限额", 5000);
await shot("risk_view");
await page.waitForFunction(() => document.getElementById("positions").innerText.includes("600000") || document.getElementById("positions").innerText.includes("510300"));
const code = (await page.locator("#positions").innerText()).includes("600000") ? "600000" : "510300";
const position = page.locator("#positions .item").filter({hasText: code}).first();
await position.scrollIntoViewIfNeeded();
await position.click();
await page.locator("#position-detail").scrollIntoViewIfNeeded();
await hold("持仓明细", 6000);
await shot("position_detail");
await page.locator("#drawdown-curve").scrollIntoViewIfNeeded();
await hold("回撤与风险预算", 5000);
await page.click('.tabs button[data-tab="strategies"]');
await sample("strategies");
await hold("八个策略族", 6000);
await shot("strategy_overview");
await page.locator("#strategies .item").first().scrollIntoViewIfNeeded();
await page.locator("#strategies .item").first().click();
await hold("策略明细", 5000);
await page.click('.tabs button[data-tab="trading"]');
await page.locator("#exits").scrollIntoViewIfNeeded();
await hold("退出意图与重试", 6000);
await page.locator("#orders").scrollIntoViewIfNeeded();
await page.waitForFunction(() => document.getElementById("orders").innerText.includes("ord-"));
await page.locator("#orders .item").first().click();
await sample("order-timeline");
await hold("订单生命周期", 6000);
await page.locator("#order-timeline").scrollIntoViewIfNeeded();
await shot("order_timeline");
await page.waitForFunction(() => {
  const orders = document.getElementById("orders").innerText;
  const fills = document.getElementById("fills").innerText;
  return (orders.includes("CANCELLED") || orders.includes("PARTIAL")) && (orders.includes("FILLED") || fills.includes("buy") || fills.includes("sell"));
}, null, {timeout: 45000});
await hold("部分成交与撤单", 6000);
await page.locator("#notifications").scrollIntoViewIfNeeded();
await hold("通知", 5000);
await page.locator("#alerts").scrollIntoViewIfNeeded();
await hold("告警", 5000);
await context.setOffline(true);
await page.evaluate(() => window.dispatchEvent(new Event("offline")));
await page.locator("#offline-banner").scrollIntoViewIfNeeded();
await hold("模拟离线 / SIMULATED offline", 6000);
await shot("offline_state");
await context.setOffline(false);
await page.evaluate(() => window.dispatchEvent(new Event("online")));
await page.waitForFunction(() => document.getElementById("freshness").innerText.includes("fresh") || document.getElementById("market").innerText.includes("600000"));
await sample("recovered");
await page.click('.tabs button[data-tab="trading"]');
await page.waitForFunction(() => {
  const text = document.getElementById("orders").innerText + document.getElementById("order-timeline").innerText + document.getElementById("alerts").innerText;
  return text.includes("REJECTED") && (text.includes("total_exposure_limit") || text.includes("single_name_limit") || text.includes("risk reject"));
}, null, {timeout: 45000});
const rejected = await page.evaluate(() => {
  const item = [...document.querySelectorAll("#orders .item")].find((node) => (node.textContent || "").includes("REJECTED"));
  if (item) item.click();
  return item ? item.textContent : "";
});
await page.locator("#order-timeline").scrollIntoViewIfNeeded();
await hold("风险限额拒单 " + rejected, 6000);
await page.waitForFunction(() => document.getElementById("orders").innerText.includes("CANCELLED"), null, {timeout: 30000});
await hold("撤单", 5000);
await page.waitForFunction(() => {
  const exits = document.getElementById("exits").innerText;
  const retries = document.getElementById("exit-retries").innerText;
  return exits.includes("COMPLETED") && (retries.includes("FILLED") || retries.includes("retry-"));
}, null, {timeout: 45000});
await page.locator("#exits").scrollIntoViewIfNeeded();
await hold("退出意图重试完成", 6000);
await hold("继续观察引擎步进", 14000);
await hold("恢复连接", 8000);
fs.writeFileSync(`${outDir}/phase1-engine-events.json`, JSON.stringify(samples, null, 2));
const video = page.video();
await context.close();
await browser.close();
fs.copyFileSync(await video.path(), `${outDir}/phase1-engine-demo.webm`);
console.log(await video.path());

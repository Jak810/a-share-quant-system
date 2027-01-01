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

// The live PAPER poller replaces dashboard rows. Retry transient detachments
// and re-resolve the locator rather than aborting a valid recording.
async function scrollStable(locator, attempts = 8) {
  let lastError;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      await locator.waitFor({state: "attached", timeout: 4000});
      await locator.scrollIntoViewIfNeeded({timeout: 4000});
      return;
    } catch (error) {
      lastError = error;
      if (!/not attached|detached|Timeout/i.test(error.message)) throw error;
      await page.waitForTimeout(200);
    }
  }
  throw lastError || new Error("Could not scroll a stable dashboard element");
}

async function clickStable(locator, attempts = 8) {
  let lastError;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      await locator.waitFor({state: "visible", timeout: 4000});
      await locator.click({timeout: 4000});
      return;
    } catch (error) {
      lastError = error;
      if (!/not attached|detached|Timeout/i.test(error.message)) throw error;
      await page.waitForTimeout(200);
    }
  }
  throw lastError || new Error("Could not click a stable dashboard element");
}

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
  let tick = 0;
  while (Date.now() - start < ms) {
    await caption(text + " · SIMULATED/PAPER");
    await page.evaluate((step) => window.scrollBy(0, step % 2 === 0 ? 10 : -10), tick);
    tick += 1;
    await page.waitForTimeout(350);
  }
}
async function shot(name) {
  await page.evaluate(() => {
    const node = document.getElementById("demo-caption");
    if (node) node.hidden = true;
  });
  await page.evaluate(() => window.scrollTo(0, 0));
  if (name === "position_detail") await scrollStable(page.locator("#position-detail"));
  if (name === "risk_view") await scrollStable(page.locator("#risk-gauges"));
  if (name === "order_timeline") await scrollStable(page.locator("#order-timeline"));
  if (name === "market_quotes") await page.evaluate(() => window.scrollTo(0, 0));
  if (name === "chart_crosshair" || name === "chart_zoom") {
    await scrollStable(page.locator("#kline"));
  }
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
await hold("未连接", 4000);
await page.fill("#api-url", `http://127.0.0.1:${port}`);
await page.fill("#api-password", "local-demo-password");
await page.click("#login");
await page.waitForFunction(() => document.getElementById("market").innerText.includes("600000") && document.getElementById("chart-scale").innerText.includes("自"));
await page.click("#open-settings");
await hold("设置与诊断", 3500);
await page.click("#close-settings");
await scrollStable(page.locator("#module-market"));
await sample("market");
await hold("行情与K线", 4000);
await shot("market_quotes");
const first = await page.locator("#engine-clock").textContent();
await page.waitForFunction((previous) => document.getElementById("engine-clock").textContent !== previous, first, {timeout: 30000});
await sample("quote-update");
await hold("行情已自动更新", 4000);
await page.click('[data-timeframe="5m"]');
await scrollStable(page.locator("#kline"));
await hold("切换5分钟K线", 3500);
const scaleBefore = await page.locator("#chart-scale").innerText();
await page.click("#chart-zoom-in");
await page.waitForFunction((previous) => document.getElementById("chart-scale").innerText !== previous, scaleBefore);
await hold("按钮放大 " + await page.locator("#chart-scale").innerText(), 3500);
await shot("chart_zoom");
const scaleIn = await page.locator("#chart-scale").innerText();
await page.click("#chart-zoom-out");
await page.waitForFunction((previous) => document.getElementById("chart-scale").innerText !== previous, scaleIn);
await hold("按钮缩小 " + await page.locator("#chart-scale").innerText(), 3500);
await scrollStable(page.locator("#kline"));
let box = await page.locator("#kline").boundingBox();
await page.mouse.move(box.x + box.width * 0.55, box.y + box.height * 0.45);
const scaleWheel = await page.locator("#chart-scale").innerText();
await page.mouse.wheel(0, -240);
await page.waitForFunction((previous) => document.getElementById("chart-scale").innerText !== previous, scaleWheel);
await hold("滚轮放大 " + await page.locator("#chart-scale").innerText(), 3500);
await scrollStable(page.locator("#kline"));
box = await page.locator("#kline").boundingBox();
await page.mouse.move(box.x + box.width * 0.55, box.y + box.height * 0.45);
const scaleWheelIn = await page.locator("#chart-scale").innerText();
await page.mouse.wheel(0, 240);
await page.waitForFunction((previous) => document.getElementById("chart-scale").innerText !== previous, scaleWheelIn);
await hold("滚轮缩小 " + await page.locator("#chart-scale").innerText(), 3500);
await scrollStable(page.locator("#kline"));
box = await page.locator("#kline").boundingBox();
const beforeDrag = await page.locator("#chart-scale").innerText();
await page.mouse.move(box.x + box.width * 0.72, box.y + box.height * 0.42);
await page.mouse.down();
await page.mouse.move(box.x + box.width * 0.28, box.y + box.height * 0.42, {steps: 18});
await page.mouse.up();
await page.waitForFunction((previous) => document.getElementById("chart-scale").innerText !== previous, beforeDrag);
await hold("拖动滚动到更早K线 " + await page.locator("#chart-scale").innerText(), 3500);
await scrollStable(page.locator("#kline"));
box = await page.locator("#kline").boundingBox();
await page.mouse.move(box.x + box.width * 0.55, box.y + box.height * 0.42);
await page.waitForFunction(() => {
  const readout = document.getElementById("chart-readout");
  return readout && !readout.hidden && readout.innerText.includes("收");
});
await hold("十字光标浮层与均线 " + await page.locator("#chart-readout").innerText(), 3500);
await shot("chart_crosshair");
await page.click('[data-timeframe="1D"]');
await hold("日线", 4000);
await page.click('[data-timeframe="1m"]');
await page.click('.tabs button[data-tab="account"]');
await sample("account");
await hold("账户与风险", 4000);
await shot("account_summary");
await scrollStable(page.locator("#risk-gauges"));
await hold("风险预算与限额", 4000);
await shot("risk_view");
await page.waitForFunction(() => document.getElementById("positions").innerText.includes("600000") || document.getElementById("positions").innerText.includes("510300"));
const code = (await page.locator("#positions").innerText()).includes("600000") ? "600000" : "510300";
const position = page.locator("#positions .item").filter({hasText: code}).first();
await scrollStable(position);
await position.click();
await scrollStable(page.locator("#position-detail"));
await page.waitForFunction(() => document.getElementById("position-detail").innerText.includes("可卖") && document.getElementById("position-detail").innerText.includes("成本"));
await hold("持仓明细", 4000);
await shot("position_detail");
await scrollStable(page.locator("#drawdown-curve"));
await hold("回撤与风险预算", 4000);
await page.click('.tabs button[data-tab="strategies"]');
await sample("strategies");
await hold("八个策略族", 4000);
await shot("strategy_overview");
await scrollStable(page.locator("#strategies .item").first());
await clickStable(page.locator("#strategies .item").first());
await hold("策略明细", 4000);
await page.click('.tabs button[data-tab="trading"]');
await scrollStable(page.locator("#exits"));
await hold("退出意图与重试", 4000);
await scrollStable(page.locator("#orders"));
await page.waitForFunction(() => document.getElementById("orders").innerText.includes("ord-"));
await page.locator("#orders .item").first().click();
await page.waitForFunction(() => {
  const text = document.getElementById("order-timeline").innerText;
  return text.includes("CREATED") || text.includes("RISK_CHECK") || text.includes("FILLED") || text.includes("CANCELLED") || /\d{2}:\d{2}:\d{2}/.test(text);
});
await sample("order-timeline");
await hold("订单生命周期", 4000);
await scrollStable(page.locator("#order-timeline"));
await shot("order_timeline");
await page.waitForFunction(() => {
  const orders = document.getElementById("orders").innerText;
  const fills = document.getElementById("fills").innerText;
  const hasCancelledOrPartial = /CANCELLED|PARTIAL|已撤销|部分成交/.test(orders);
  const hasFill = /FILLED|已成交|buy|sell|买入|卖出/.test(orders + "\\n" + fills);
  return hasCancelledOrPartial && hasFill;
}, null, {timeout: 45000});
await hold("部分成交与撤单", 4000);
await scrollStable(page.locator("#notifications"));
await hold("通知", 4000);
await scrollStable(page.locator("#alerts"));
await hold("告警", 4000);
await context.setOffline(true);
await page.evaluate(() => window.dispatchEvent(new Event("offline")));
await scrollStable(page.locator("#offline-banner"));
await hold("模拟离线 / SIMULATED offline", 4000);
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
await scrollStable(page.locator("#order-timeline"));
await hold("风险限额拒单 " + rejected, 4000);
await page.waitForFunction(() => /CANCELLED|已撤销/.test(document.getElementById("orders").innerText), null, {timeout: 30000});
await hold("撤单", 4000);
await page.waitForFunction(() => {
  const exits = document.getElementById("exits").innerText;
  const retries = document.getElementById("exit-retries").innerText;
  return exits.includes("COMPLETED") && (retries.includes("FILLED") || retries.includes("retry-"));
}, null, {timeout: 45000});
await scrollStable(page.locator("#exits"));
await hold("退出意图重试完成", 4000);
for (const tab of ["market", "account", "strategies", "trading", "market", "account"]) {
  await page.click('.tabs button[data-tab="' + tab + '"]');
  await hold("继续观察 " + tab, 4000);
}
await hold("恢复连接", 4000);
await page.click('.tabs button[data-tab="trading"]');
await hold("退出重试记录", 4000);
await page.click('.tabs button[data-tab="market"]');
await hold("回到行情", 4000);
await page.click("#chart-zoom-in");
await page.waitForFunction(() => document.getElementById("chart-scale").innerText.includes("根K线"));
await hold("再次放大K线 " + await page.locator("#chart-scale").innerText(), 3500);
const scaleAgain = await page.locator("#chart-scale").innerText();
await page.click("#chart-zoom-out");
await page.waitForFunction((previous) => document.getElementById("chart-scale").innerText !== previous, scaleAgain);
await hold("再次缩小K线 " + await page.locator("#chart-scale").innerText(), 3500);
fs.writeFileSync(`${outDir}/phase1-engine-events.json`, JSON.stringify(samples, null, 2));
const video = page.video();
await context.close();
await browser.close();
fs.copyFileSync(await video.path(), `${outDir}/phase1-engine-demo.webm`);
console.log(await video.path());

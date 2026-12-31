#!/usr/bin/env node
// Local PAPER demo backend. Serves the mobile PWA and seeded SIMULATED data.
// Not a broker and not a live trading service.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "mobile");
const PORT = Number(process.env.QIYUN_DEMO_PORT || 8788);
const TOKEN = "d".repeat(64);
const PASSWORD = "local-demo-password";

const FAMILIES = [
  ["multi_factor", "genuine / value blocked_on_data"],
  ["statistical_arbitrage", "LONG_ONLY_APPROXIMATION"],
  ["machine_learning", "genuine"],
  ["trend_momentum", "genuine"],
  ["volatility", "genuine / VRP blocked"],
  ["portfolio_optimization", "genuine / factor neutrality approximation"],
  ["market_microstructure", "blocked_on_data"],
  ["adaptive_reinforcement", "genuine / RL approximation"],
];

function send(res, status, body, type = "application/json") {
  res.writeHead(status, {
    "content-type": type,
    "cache-control": "no-store",
    "access-control-allow-origin": "*",
    "access-control-allow-headers": "content-type,authorization,x-qiyun-request",
  });
  res.end(typeof body === "string" || Buffer.isBuffer(body) ? body : JSON.stringify(body));
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  if (req.method === "OPTIONS") return send(res, 204, "");
  if (url.pathname === "/api/login" && req.method === "POST") {
    return send(res, 200, {ok: true, token: TOKEN, expires_at: 9999999999});
  }
  if (url.pathname.startsWith("/api/")) {
    if (url.pathname === "/api/approvals") {
      return send(res, 403, {error: "mobile_approvals_disabled", approvals_enabled: false, live_permission: false});
    }
    const auth = req.headers.authorization || "";
    if (auth !== "Bearer " + TOKEN) return send(res, 401, {error: "unauthorized"});
    if (url.pathname === "/api/overview") {
      return send(res, 200, {connected: true, account_id: "paper-demo", latest: {session_date: "2026-12-31", cash: 98995, market_value: 1025, total_asset: 100020, positions: [{code: "600000", quantity: 100}]}});
    }
    if (url.pathname === "/api/market") {
      return send(res, 200, {quotes: [{code: "600000", price: 10.25, label: "SIMULATED/PAPER"}, {code: "920001", price: 12.4, label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/strategies") {
      return send(res, 200, {strategies: FAMILIES.map(([family, capability]) => ({family, capability, status: "CATALOG", label: "SIMULATED/PAPER"})), live_permission: false});
    }
    if (url.pathname === "/api/signals") {
      return send(res, 200, {signals: [{code: "600000", family: "trend_momentum", label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/risk") {
      return send(res, 200, {risk: [{summary: "单票暴露", usage: "10%", limit: "25%", label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/positions") {
      return send(res, 200, {positions: [{code: "600000", quantity: 100, label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/orders") {
      return send(res, 200, {orders: [{code: "600000", side: "buy", status: "FILLED", label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/fills") {
      return send(res, 200, {fills: [{code: "600000", side: "buy", quantity: 100, label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/cash") {
      return send(res, 200, {cash: [{cash: 98995, market_value: 1025, label: "SIMULATED/PAPER"}], live_permission: false});
    }
    if (url.pathname === "/api/alerts") {
      return send(res, 200, {alerts: [{message: "SIMULATED/PAPER risk within limits", severity: "INFO"}], live_permission: false});
    }
    if (url.pathname === "/api/reports" || url.pathname === "/api/research") {
      const row = {title: "SIMULATED/PAPER walk-forward research", label: "SIMULATED/PAPER"};
      return send(res, 200, url.pathname === "/api/research" ? {research: [row], live_permission: false} : {reports: [row], live_permission: false});
    }
    if (url.pathname === "/api/notifications") {
      const after = Number(url.searchParams.get("after_seq") || "0");
      const all = [
        {seq: 1, body: "SIMULATED/PAPER signal 600000", label: "SIMULATED/PAPER"},
        {seq: 2, body: "SIMULATED/PAPER risk check", label: "SIMULATED/PAPER"},
      ];
      return send(res, 200, {notifications: all.filter((row) => row.seq > after), live_permission: false});
    }
    if (url.pathname === "/api/logout") return send(res, 200, {ok: true});
    return send(res, 404, {error: "not_found"});
  }
  const file = url.pathname === "/" ? "/index.html" : url.pathname;
  const full = path.join(ROOT, file);
  if (!full.startsWith(ROOT) || !fs.existsSync(full)) return send(res, 404, "missing", "text/plain");
  const type = full.endsWith(".html") ? "text/html; charset=utf-8" : full.endsWith(".js") ? "text/javascript" : "application/octet-stream";
  send(res, 200, fs.readFileSync(full), type);
});

server.listen(PORT, "127.0.0.1", () => {
  console.log("SIMULATED/PAPER demo http://127.0.0.1:" + PORT + "/ password " + PASSWORD);
});

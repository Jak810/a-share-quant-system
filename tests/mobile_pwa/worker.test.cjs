#!/usr/bin/env node
// Unit tests for cloudflare/worker/src/index.js and scripts/verify_mobile_backend.sh.
"use strict";
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {execFile} = require("node:child_process");
const {promisify} = require("node:util");
const execFileAsync = promisify(execFile);
const {DatabaseSync} = require("node:sqlite");
const {test, before} = require("node:test");

const ROOT = path.resolve(__dirname, "../..");
const APP_ORIGIN = "https://jak810.github.io";
const TEST_PASSWORD = "test-mobile-secret-password-2026";
const TEST_DATA_KEY = "0123456789abcdef0123456789abcdef0123456789abcdef";

let worker;

function createMockD1() {
  const db = new DatabaseSync(":memory:");
  const migDir = path.join(ROOT, "cloudflare", "worker", "migrations");
  for (const file of fs.readdirSync(migDir).filter(f => f.endsWith(".sql")).sort()) {
    db.exec(fs.readFileSync(path.join(migDir, file), "utf8"));
  }
  return {
    _db: db,
    prepare(sql) {
      let params = [];
      const stmt = {
        bind(...args) { params = args; return stmt; },
        async first() { return db.prepare(sql).get(...params) || null; },
        async all() { return {results: db.prepare(sql).all(...params)}; },
        async run() { return db.prepare(sql).run(...params); }
      };
      return stmt;
    },
    async batch(statements) {
      for (const s of statements) await s.run();
    }
  };
}


function stableJson(value) {
  if (Array.isArray(value)) return "[" + value.map(stableJson).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort().map(key => JSON.stringify(key) + ":" + stableJson(value[key])).join(",") + "}";
  return JSON.stringify(value);
}
function paperPackage(sessions, batchSuffix) {
  const unsigned = {
    schema_version: 1,
    environment: "PAPER",
    account: {
      account_id: "paper-sync",
      initial_cash: 100000,
      created_at: "2027-01-01T00:00:00+00:00"
    },
    sessions
  };
  const digest = createHash("sha256").update(stableJson(unsigned)).digest("hex");
  return {...unsigned, batch_id: "sync-batch-" + batchSuffix, payload_sha256: digest};
}
function paperSession(day, cash, marketValue = 0) {
  return {
    session_date: day, cash, market_value: marketValue,
    total_asset: cash + marketValue, realized_pnl: 0, unrealized_pnl: 0,
    positions: [], data_sha256: "a".repeat(64), calendar_sha256: "b".repeat(64),
    data_source: "SIMULATED_SYNTHETIC_BARS", calendar_source: "PHASE1_RULE_CALENDAR_NOT_EXCHANGE_CERTIFIED"
  };
}

function makeEnv(db) {
  return {
    DB: db,
    APP_ORIGIN,
    MOBILE_PASSWORD: TEST_PASSWORD,
    PAPER_DATA_KEY: TEST_DATA_KEY
  };
}

async function call(env, method, pathname, {origin = APP_ORIGIN, token = null, body = null, dataKey = null, reqHeader = "1", ip = "203.0.113.10"} = {}) {
  const headers = new Headers();
  if (origin) headers.set("Origin", origin);
  if (reqHeader) headers.set("X-Qiyun-Request", reqHeader);
  if (token) headers.set("Authorization", "Bearer " + token);
  if (dataKey) headers.set("X-Qiyun-Data-Key", dataKey);
  if (ip) headers.set("CF-Connecting-IP", ip);
  if (body !== null) headers.set("Content-Type", "application/json");
  const req = new Request("https://qiyun-mobile-api.example.workers.dev" + pathname, {
    method,
    headers,
    body: body !== null ? JSON.stringify(body) : undefined
  });
  const res = await worker.fetch(req, env);
  return {status: res.status, json: await res.json().catch(() => null), headers: res.headers};
}

before(async () => {
  const mod = await import(pathToFileURL(path.join(ROOT, "cloudflare", "worker", "src", "index.js")).href);
  worker = mod.default;
});

test("Worker /health reports paper-read-only, live_permission:false, approvals_enabled:false, and endpoints", async () => {
  const env = makeEnv(createMockD1());
  const res = await call(env, "GET", "/health", {origin: null, reqHeader: null});
  assert.equal(res.status, 200);
  assert.equal(res.json.ok, true);
  assert.equal(res.json.mode, "paper-read-only");
  assert.equal(res.json.live_permission, false);
  assert.equal(res.json.approvals_enabled, false);
  for (const ep of ["/api/overview", "/api/dashboard", "/api/exits", "/api/sync", "/api/positions", "/api/orders", "/api/alerts", "/api/reports"]) {
    assert.ok(res.json.endpoints.includes(ep), "missing endpoint " + ep);
  }
  assert.equal(res.json.endpoints.includes("/api/approvals"), false);
});

test("Worker rejects foreign origin (403) and unauthenticated requests (401)", async () => {
  const env = makeEnv(createMockD1());
  for (const p of ["/api/dashboard", "/api/exits", "/api/sync", "/api/positions", "/api/orders", "/api/alerts", "/api/reports", "/api/approvals"]) {
    const foreign = await call(env, "GET", p, {origin: "https://evil.example"});
    assert.equal(foreign.status, 403);
    const unauth = await call(env, "GET", p);
    assert.equal(unauth.status, 401);
  }
});

test("Worker dashboard and exits routes exist and represent an empty D1 without invented values", async () => {
  const env = makeEnv(createMockD1());
  const login = await call(env, "POST", "/api/login", {body: {password: TEST_PASSWORD}});
  assert.equal(login.status, 200);
  const token = login.json.token;
  const dashboard = await call(env, "GET", "/api/dashboard", {token});
  assert.equal(dashboard.status, 200);
  assert.equal(dashboard.json.connected, false);
  assert.equal(dashboard.json.label, "SIMULATED/PAPER");
  assert.equal(dashboard.json.live_permission, false);
  assert.deepEqual(dashboard.json.quotes, []);
  assert.deepEqual(dashboard.json.orders, []);
  assert.equal(dashboard.json.cash, null);
  assert.equal(dashboard.json.equity, null);
  assert.equal(dashboard.json.terminal.account, null);
  const exits = await call(env, "GET", "/api/exits", {token});
  assert.equal(exits.status, 200);
  assert.deepEqual(exits.json.exits, []);
  assert.equal(exits.json.live_permission, false);
});


test("Worker /api/sync imports once, appends verified sessions, and rejects altered or out-of-order history", async () => {
  const env = makeEnv(createMockD1());
  const login = await call(env, "POST", "/api/login", {body: {password: TEST_PASSWORD}});
  const token = login.json.token;
  const first = paperPackage([paperSession("2027-01-01", 100000)], "0001");
  const imported = await call(env, "POST", "/api/sync", {token, dataKey: TEST_DATA_KEY, body: first});
  assert.equal(imported.status, 200);
  assert.equal(imported.json.inserted_sessions, 1);
  assert.equal(imported.json.idempotent, false);

  const second = paperPackage([
    paperSession("2027-01-01", 100000),
    paperSession("2027-01-02", 99900, 100)
  ], "0002");
  const appended = await call(env, "POST", "/api/sync", {token, dataKey: TEST_DATA_KEY, body: second});
  assert.equal(appended.status, 200);
  assert.equal(appended.json.inserted_sessions, 1);
  assert.equal(appended.json.idempotent, false);
  const replay = await call(env, "POST", "/api/sync", {token, dataKey: TEST_DATA_KEY, body: second});
  assert.equal(replay.status, 200);
  assert.equal(replay.json.idempotent, true);
  assert.equal(env.DB._db.prepare("SELECT COUNT(*) AS n FROM paper_sessions WHERE account_id='paper-sync'").get().n, 2);

  const missingAnchor = paperPackage([paperSession("2027-01-03", 99800, 200)], "gap-0001");
  const gapRejected = await call(env, "POST", "/api/sync", {token, dataKey: TEST_DATA_KEY, body: missingAnchor});
  assert.equal(gapRejected.status, 409);
  assert.equal(gapRejected.json.error, "sync_anchor_missing");
  assert.equal(env.DB._db.prepare("SELECT COUNT(*) AS n FROM paper_sessions WHERE account_id='paper-sync'").get().n, 2);

  const altered = paperPackage([
    paperSession("2027-01-01", 99999),
    paperSession("2027-01-02", 99900, 100)
  ], "0003");
  const conflict = await call(env, "POST", "/api/sync", {token, dataKey: TEST_DATA_KEY, body: altered});
  assert.equal(conflict.status, 409);
  assert.equal(conflict.json.error, "paper_session_conflict");

  const outOfOrder = paperPackage([paperSession("2026-12-31", 100000), paperSession("2027-01-02", 100000)], "0004");
  const rejected = await call(env, "POST", "/api/sync", {token, dataKey: TEST_DATA_KEY, body: outOfOrder});
  assert.equal(rejected.status, 409);
  assert.equal(rejected.json.error, "out_of_order_session");
  const noKey = await call(env, "POST", "/api/sync", {token, body: second});
  assert.equal(noKey.status, 403);
  assert.equal(noKey.json.error, "data_key_rejected");
});

test("Worker F4: GET and POST /api/approvals are disabled (403), write nothing to D1, and keep live_permission:false", async () => {
  const db = createMockD1();
  const env = makeEnv(db);
  const login = await call(env, "POST", "/api/login", {body: {password: TEST_PASSWORD}});
  assert.equal(login.status, 200);
  const token = login.json.token;

  const digest = "a".repeat(64);
  for (const attempt of [
    ["GET", "/api/approvals?request_sha256=" + digest, null],
    ["POST", "/api/approvals", {request_sha256: digest, approver_id: "owner-1"}],
    ["POST", "/api/approvals", {request_sha256: digest, approver_id: "owner-2", enable_live: true, live: true}]
  ]) {
    const res = await call(env, attempt[0], attempt[1], {token, body: attempt[2]});
    assert.equal(res.status, 403);
    assert.equal(res.json.error, "mobile_approvals_disabled");
    assert.equal(res.json.approvals_enabled, false);
    assert.equal(res.json.live_permission, false);
    assert.equal(res.json.dual_approval_complete, undefined);
  }
  const count = db._db.prepare("SELECT COUNT(*) AS n FROM paper_approvals").get().n;
  assert.equal(count, 0, "paper_approvals must remain empty when disabled");
});

test("Worker read-only endpoints return expected arrays and live_permission:false", async () => {
  const db = createMockD1();
  const env = makeEnv(db);
  const login = await call(env, "POST", "/api/login", {body: {password: TEST_PASSWORD}});
  const token = login.json.token;

  const pos = await call(env, "GET", "/api/positions", {token});
  assert.equal(pos.status, 200);
  assert.deepEqual(pos.json.positions, []);
  assert.equal(pos.json.live_permission, false);

  const ord = await call(env, "GET", "/api/orders", {token});
  assert.equal(ord.status, 200);
  assert.deepEqual(ord.json.orders, []);
  assert.equal(ord.json.live_permission, false);

  const alt = await call(env, "GET", "/api/alerts", {token});
  assert.equal(alt.status, 200);
  assert.deepEqual(alt.json.alerts, []);
  assert.equal(alt.json.live_permission, false);

  const rep = await call(env, "GET", "/api/reports", {token});
  assert.equal(rep.status, 200);
  assert.deepEqual(rep.json.reports, []);
  assert.equal(rep.json.live_permission, false);

  const strategies = await call(env, "GET", "/api/strategies", {token});
  assert.equal(strategies.status, 200);
  assert.equal(strategies.json.strategies.length, 8);
  assert.equal(strategies.json.live_permission, false);
  assert.ok(strategies.json.strategies.every(row => row.label === "SIMULATED/PAPER" && row.capability));

  const cash = await call(env, "GET", "/api/cash", {token});
  assert.equal(cash.status, 200);
  assert.deepEqual(cash.json.cash, []);
  assert.equal(cash.json.live_permission, false);

  const fills = await call(env, "GET", "/api/fills", {token});
  assert.equal(fills.status, 200);
  assert.deepEqual(fills.json.fills, []);

  const research = await call(env, "GET", "/api/research", {token});
  assert.equal(research.status, 200);
  assert.deepEqual(research.json.research, []);

  const out = await call(env, "POST", "/api/logout", {token});
  assert.equal(out.status, 200);
  const after = await call(env, "GET", "/api/positions", {token});
  assert.equal(after.status, 401);
});

test("F6: scripts/verify_mobile_backend.sh passes against local Worker wrapper and never prints secrets", async () => {
  const db = createMockD1();
  const env = makeEnv(db);
  const server = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const body = chunks.length ? Buffer.concat(chunks) : undefined;
    const headers = new Headers();
    for (const [k, v] of Object.entries(req.headers)) {
      if (v !== undefined) headers.set(k, Array.isArray(v) ? v.join(", ") : v);
    }
    headers.set("CF-Connecting-IP", "203.0.113.20");
    const wReq = new Request("https://local.workers.dev" + req.url, {method: req.method, headers, body});
    const wRes = await worker.fetch(wReq, env);
    const outHeaders = {};
    wRes.headers.forEach((v, k) => { outHeaders[k] = v; });
    res.writeHead(wRes.status, outHeaders);
    res.end(Buffer.from(await wRes.arrayBuffer()));
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  try {
    const port = server.address().port;
    const {stdout: output} = await execFileAsync("bash", [path.join(ROOT, "scripts", "verify_mobile_backend.sh")], {
      encoding: "utf8",
      env: {
        ...process.env,
        QIYUN_MOBILE_API_URL: "http://127.0.0.1:" + port,
        QIYUN_MOBILE_PASSWORD: TEST_PASSWORD,
        QIYUN_ALLOW_LOCALHOST_TEST: "1"
      }
    });
    assert.ok(output.includes("ALL MOBILE BACKEND VERIFICATION CHECKS PASSED"));
    assert.equal(output.includes(TEST_PASSWORD), false, "password must never appear in output");
    assert.equal(/[a-f0-9]{64}/.test(output), false, "session token must never appear in output");
  } finally {
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
});

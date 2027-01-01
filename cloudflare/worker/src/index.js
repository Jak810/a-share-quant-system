const SESSION_TTL_SECONDS = 60 * 60 * 8;
const LOGIN_WINDOW_SECONDS = 15 * 60;
const LOGIN_MAX_ATTEMPTS = 5;

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers } });
}
function originAllowed(request, env) { return request.headers.get("Origin") === env.APP_ORIGIN; }
function cors(request, env) {
  const origin = request.headers.get("Origin");
  if (!origin || origin !== env.APP_ORIGIN) return {};
  return { "access-control-allow-origin": origin, "access-control-allow-credentials": "false", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "content-type,authorization,x-qiyun-request,x-qiyun-data-key", "vary": "Origin" };
}
async function sha256(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" || left.length !== right.length) return false;
  let difference = 0;
  for (let i = 0; i < left.length; i += 1) difference |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return difference === 0;
}
function randomToken() {
  return [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function requireBrowserRequest(request, env) { return originAllowed(request, env) && request.headers.get("X-Qiyun-Request") === "1"; }
async function authenticated(request, env) {
  const header = request.headers.get("Authorization") || "";
  if (!header.startsWith("Bearer ")) return null;
  const token = header.slice(7);
  if (!/^[a-f0-9]{64}$/.test(token)) return null;
  const row = await env.DB.prepare("SELECT session_hash, expires_at FROM mobile_sessions WHERE session_hash = ?").bind(await sha256(token)).first();
  if (!row || row.expires_at <= Math.floor(Date.now() / 1000)) return null;
  return row;
}
async function consumeLoginAttempt(request, env, now) {
  const ip = request.headers.get("CF-Connecting-IP");
  if (!ip) throw new Error("trusted_client_ip_unavailable");
  const key = await sha256(`qiyun-login-ip:${ip}`);
  const row = await env.DB.prepare(`
    INSERT INTO mobile_login_attempts(ip_hash, window_started_at, attempts)
    VALUES(?, ?, 1)
    ON CONFLICT(ip_hash) DO UPDATE SET
      attempts = CASE WHEN mobile_login_attempts.window_started_at <= ? THEN 1 ELSE mobile_login_attempts.attempts + 1 END,
      window_started_at = CASE WHEN mobile_login_attempts.window_started_at <= ? THEN ? ELSE mobile_login_attempts.window_started_at END
    RETURNING attempts
  `).bind(key, now, now - LOGIN_WINDOW_SECONDS, now - LOGIN_WINDOW_SECONDS, now).first();
  return row?.attempts ?? LOGIN_MAX_ATTEMPTS + 1;
}

function stableJson(value) {
  if (Array.isArray(value)) return "[" + value.map(stableJson).join(",") + "]";
  if (value && typeof value === "object") return "{" + Object.keys(value).sort().map((key) => JSON.stringify(key) + ":" + stableJson(value[key])).join(",") + "}";
  return JSON.stringify(value);
}
function validHash(value) { return typeof value === "string" && /^[a-f0-9]{64}$/.test(value); }
function validMoney(value) { return typeof value === "number" && Number.isFinite(value) && value >= 0; }
async function validatePaperPackage(pkg) {
  if (!pkg || pkg.schema_version !== 1 || pkg.environment !== "PAPER" || !pkg.account || !Array.isArray(pkg.sessions) || pkg.sessions.length < 1 || pkg.sessions.length > 90 || typeof pkg.batch_id !== "string" || !/^[A-Za-z0-9_-]{8,80}$/.test(pkg.batch_id)) throw new Error("invalid_paper_package");
  if (typeof pkg.account.account_id !== "string" || !/^[A-Za-z0-9_-]{3,64}$/.test(pkg.account.account_id)) throw new Error("invalid_account_id");
  if (!validMoney(pkg.account.initial_cash) || pkg.account.initial_cash <= 0) throw new Error("invalid_initial_cash");
  if (typeof pkg.account.created_at !== "string" || !/^\d{4}-\d{2}-\d{2}(T.*)?$/.test(pkg.account.created_at)) throw new Error("invalid_created_at");
  const dates = new Set();
  let previousDate = "";
  for (const row of pkg.sessions) {
    if (!row || typeof row.session_date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(row.session_date) || dates.has(row.session_date)) throw new Error("invalid_or_duplicate_session_date");
    if (previousDate && row.session_date <= previousDate) throw new Error("sessions_must_be_ascending");
    previousDate = row.session_date;
    dates.add(row.session_date);
    for (const field of ["cash", "market_value", "total_asset"]) if (!validMoney(row[field])) throw new Error("invalid_" + field);
    for (const field of ["realized_pnl", "unrealized_pnl"]) if (typeof row[field] !== "number" || !Number.isFinite(row[field])) throw new Error("invalid_" + field);
    if (!Array.isArray(row.positions) || row.positions.length > 1000 || !validHash(row.data_sha256) || !validHash(row.calendar_sha256) ||
        typeof row.data_source !== "string" || !row.data_source.trim() || row.data_source.length > 128 ||
        typeof row.calendar_source !== "string" || !row.calendar_source.trim() || row.calendar_source.length > 128) throw new Error("invalid_session_payload");
    const positionCodes = new Set();
    for (const position of row.positions) {
      if (!position || typeof position.code !== "string" || !/^[A-Za-z0-9._-]{1,32}$/.test(position.code) ||
          !Number.isSafeInteger(position.quantity) || position.quantity <= 0 || positionCodes.has(position.code)) throw new Error("invalid_position");
      positionCodes.add(position.code);
    }
    if (Math.abs(row.total_asset - row.cash - row.market_value) > 0.02) throw new Error("asset_total_mismatch");
  }
  const unsigned = {schema_version:pkg.schema_version, environment:pkg.environment, account:pkg.account, sessions:pkg.sessions};
  const digest = await sha256(stableJson(unsigned));
  if (!validHash(pkg.payload_sha256) || !constantTimeEqual(digest, pkg.payload_sha256)) throw new Error("payload_digest_mismatch");
  return {digest, unsigned};
}
async function syncPaperPackage(pkg, env, mode) {
  if (typeof env.PAPER_DATA_KEY !== "string" || env.PAPER_DATA_KEY.length < 32) throw new Error("paper_data_key_not_configured");
  const key = mode.request.headers.get("X-Qiyun-Data-Key") || "";
  if (!constantTimeEqual(await sha256(key), await sha256(env.PAPER_DATA_KEY))) throw new Error("data_key_rejected");
  const {digest} = await validatePaperPackage(pkg);
  const priorBatch = await env.DB.prepare("SELECT payload_sha256 FROM paper_import_batches WHERE batch_id=?").bind(pkg.batch_id).first();
  if (priorBatch) {
    if (priorBatch.payload_sha256 !== digest) throw new Error("batch_id_conflict");
    return {ok:true,idempotent:true,account_id:pkg.account.account_id,sessions:pkg.sessions.length,inserted_sessions:0,payload_sha256:digest};
  }
  const account = await env.DB.prepare(
    "SELECT account_id,initial_cash,created_at FROM paper_accounts WHERE account_id=?"
  ).bind(pkg.account.account_id).first();
  if (!account) { const imported = await importPaperPackage(pkg, env, mode); return {...imported, inserted_sessions: imported.sessions}; }
  if (Number(account.initial_cash) !== Number(pkg.account.initial_cash) ||
      account.created_at !== pkg.account.created_at) throw new Error("account_metadata_conflict");
  const latest = await env.DB.prepare(
    "SELECT MAX(session_date) AS latest_date FROM paper_sessions WHERE account_id=?"
  ).bind(pkg.account.account_id).first();
  if (latest?.latest_date && !pkg.sessions.some(row => row.session_date === latest.latest_date)) {
    throw new Error("sync_anchor_missing");
  }
  const statements = [
    env.DB.prepare("INSERT INTO paper_import_batches(batch_id,account_id,payload_sha256,imported_at) VALUES(?,?,?,?)")
      .bind(pkg.batch_id,pkg.account.account_id,digest,Math.floor(Date.now()/1000))
  ];
  let inserted = 0;
  for (const row of pkg.sessions) {
    const sessionDigest = await sha256(stableJson(row));
    const existing = await env.DB.prepare(
      "SELECT payload_sha256 FROM paper_sessions WHERE account_id=? AND session_date=?"
    ).bind(pkg.account.account_id,row.session_date).first();
    if (existing) {
      if (existing.payload_sha256 !== sessionDigest) throw new Error("paper_session_conflict");
      continue;
    }
    if (latest?.latest_date && row.session_date <= latest.latest_date) throw new Error("out_of_order_session");
    statements.push(env.DB.prepare(
      "INSERT INTO paper_sessions(account_id,session_date,cash,market_value,total_asset,realized_pnl,unrealized_pnl,positions_json,data_sha256,calendar_sha256,payload_sha256,data_source,calendar_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"
    ).bind(pkg.account.account_id,row.session_date,row.cash,row.market_value,row.total_asset,row.realized_pnl,row.unrealized_pnl,JSON.stringify(row.positions),row.data_sha256,row.calendar_sha256,sessionDigest,row.data_source,row.calendar_source));
    inserted += 1;
  }
  await env.DB.batch(statements);
  return {ok:true,idempotent:inserted===0,account_id:pkg.account.account_id,sessions:pkg.sessions.length,inserted_sessions:inserted,payload_sha256:digest};
}

async function importPaperPackage(pkg, env, mode) {
  if (typeof env.PAPER_DATA_KEY !== "string" || env.PAPER_DATA_KEY.length < 32) throw new Error("paper_data_key_not_configured");
  const key = mode.request.headers.get("X-Qiyun-Data-Key") || "";
  if (!constantTimeEqual(await sha256(key), await sha256(env.PAPER_DATA_KEY))) throw new Error("data_key_rejected");
  const {digest} = await validatePaperPackage(pkg);
  const prior = await env.DB.prepare("SELECT payload_sha256 FROM paper_import_batches WHERE batch_id=?").bind(pkg.batch_id || "").first();
  if (prior) {
    if (prior.payload_sha256 !== digest) throw new Error("batch_id_conflict");
    return {ok:true, idempotent:true, account_id:pkg.account.account_id, sessions:pkg.sessions.length, payload_sha256:digest};
  }
  const exists = await env.DB.prepare("SELECT account_id FROM paper_accounts WHERE account_id=?").bind(pkg.account.account_id).first();
  if (exists) throw new Error("account_already_exists");
  const statements = [
    env.DB.prepare("INSERT INTO paper_import_batches(batch_id,account_id,payload_sha256,imported_at) VALUES(?,?,?,?)").bind(pkg.batch_id, pkg.account.account_id, digest, Math.floor(Date.now()/1000)),
    env.DB.prepare("INSERT INTO paper_accounts(account_id,initial_cash,created_at) VALUES(?,?,?)").bind(pkg.account.account_id,pkg.account.initial_cash,pkg.account.created_at)
  ];
  for (const row of pkg.sessions) {
    const sessionDigest = await sha256(stableJson(row));
    statements.push(env.DB.prepare("INSERT INTO paper_sessions(account_id,session_date,cash,market_value,total_asset,realized_pnl,unrealized_pnl,positions_json,data_sha256,calendar_sha256,payload_sha256,data_source,calendar_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)").bind(pkg.account.account_id,row.session_date,row.cash,row.market_value,row.total_asset,row.realized_pnl,row.unrealized_pnl,JSON.stringify(row.positions),row.data_sha256,row.calendar_sha256,sessionDigest,row.data_source,row.calendar_source));
  }
  await env.DB.batch(statements);
  return {ok:true,idempotent:false,account_id:pkg.account.account_id,sessions:pkg.sessions.length,payload_sha256:digest};
}

async function handle(request, env) {
  const url = new URL(request.url);
  if (request.method === "OPTIONS") { if (!originAllowed(request, env)) return new Response(null, { status: 403 }); return new Response(null, { status: 204, headers: cors(request, env) }); }
  if (url.pathname === "/health" && request.method === "GET") return json({ ok: true, service: "qiyun-mobile-api", mode: "paper-read-only", live_permission: false, approvals_enabled: false, endpoints: ["/api/overview", "/api/dashboard", "/api/exits", "/api/sync", "/api/sessions", "/api/positions", "/api/orders", "/api/alerts", "/api/reports"] });
  if (!requireBrowserRequest(request, env)) return json({ error: "origin_or_request_rejected" }, 403, cors(request, env));
  if (url.pathname === "/api/login" && request.method === "POST") {
    const now = Math.floor(Date.now() / 1000);
    const attempts = await consumeLoginAttempt(request, env, now);
    if (attempts > LOGIN_MAX_ATTEMPTS) return json({ error: "too_many_login_attempts" }, 429, { ...cors(request, env), "retry-after": String(LOGIN_WINDOW_SECONDS) });
    const body = await request.json().catch(() => null);
    if (!body || typeof body.password !== "string" || body.password.length > 256) return json({ error: "invalid_credentials" }, 401, cors(request, env));
    if (typeof env.MOBILE_PASSWORD !== "string" || env.MOBILE_PASSWORD.length < 12) return json({ error: "authentication_not_configured" }, 503, cors(request, env));
    const supplied = await sha256(body.password);
    const expected = await sha256(env.MOBILE_PASSWORD);
    if (!constantTimeEqual(supplied, expected)) return json({ error: "invalid_credentials" }, 401, cors(request, env));
    const ip = request.headers.get("CF-Connecting-IP");
    await env.DB.prepare("DELETE FROM mobile_login_attempts WHERE ip_hash = ?").bind(await sha256(`qiyun-login-ip:${ip}`)).run();
    const token = randomToken(); const expires = now + SESSION_TTL_SECONDS;
    await env.DB.prepare("INSERT INTO mobile_sessions(session_hash, expires_at, created_at) VALUES(?,?,?)").bind(await sha256(token), expires, now).run();
    await env.DB.prepare("DELETE FROM mobile_sessions WHERE expires_at <= ?").bind(now).run();
    return json({ ok: true, token, expires_at: expires }, 200, cors(request, env));
  }
  if (url.pathname === "/api/logout" && request.method === "POST") {
    const header = request.headers.get("Authorization") || ""; const token = header.startsWith("Bearer ") ? header.slice(7) : "";
    if (/^[a-f0-9]{64}$/.test(token)) await env.DB.prepare("DELETE FROM mobile_sessions WHERE session_hash=?").bind(await sha256(token)).run();
    return json({ ok: true }, 200, cors(request, env));
  }
  if (!await authenticated(request, env)) return json({ error: "unauthorized" }, 401, cors(request, env));

  if (url.pathname === "/api/sync" && request.method === "POST") {
    const pkg = await request.json().catch(() => null);
    try { return json(await syncPaperPackage(pkg, env, {request}), 200, cors(request, env)); }
    catch (error) {
      const code = error instanceof Error ? error.message : "sync_failed";
      const status = code === "data_key_rejected" ? 403 :
        ["account_already_exists","batch_id_conflict","account_metadata_conflict","paper_session_conflict","out_of_order_session","sync_anchor_missing"].includes(code) ? 409 :
        code === "paper_data_key_not_configured" ? 503 : 400;
      return json({error:code},status,cors(request,env));
    }
  }
  if (url.pathname === "/api/import" && request.method === "POST") {
    const pkg = await request.json().catch(() => null);
    try { return json(await importPaperPackage(pkg, env, {request}), 200, cors(request, env)); }
    catch (error) { const code = error instanceof Error ? error.message : "import_failed"; const status = code === "data_key_rejected" ? 403 : code === "account_already_exists" || code === "batch_id_conflict" ? 409 : code === "paper_data_key_not_configured" ? 503 : 400; return json({error:code},status,cors(request,env)); }
  }
  if (url.pathname === "/api/backup" && request.method === "POST") {
    const key = request.headers.get("X-Qiyun-Data-Key") || "";
    if (typeof env.PAPER_DATA_KEY !== "string" || env.PAPER_DATA_KEY.length < 32) return json({error:"paper_data_key_not_configured"},503,cors(request,env));
    if (!constantTimeEqual(await sha256(key),await sha256(env.PAPER_DATA_KEY))) return json({error:"data_key_rejected"},403,cors(request,env));
    const accountId = new URL(request.url).searchParams.get("account_id");
    const account = await env.DB.prepare("SELECT account_id,initial_cash,created_at FROM paper_accounts WHERE account_id=?").bind(accountId || "").first();
    if (!account) return json({error:"account_not_found"},404,cors(request,env));
    const rows = await env.DB.prepare("SELECT session_date,cash,market_value,total_asset,realized_pnl,unrealized_pnl,positions_json,data_sha256,calendar_sha256,data_source,calendar_source FROM paper_sessions WHERE account_id=? ORDER BY session_date").bind(accountId).all();
    if (!(rows.results || []).length) return json({error:"no_paper_sessions_to_backup"},409,cors(request,env));
    const pkg = {schema_version:1,environment:"PAPER",account,sessions:(rows.results||[]).map(row=>({session_date:row.session_date,cash:row.cash,market_value:row.market_value,total_asset:row.total_asset,realized_pnl:row.realized_pnl,unrealized_pnl:row.unrealized_pnl,positions:JSON.parse(row.positions_json),data_sha256:row.data_sha256,calendar_sha256:row.calendar_sha256,data_source:row.data_source,calendar_source:row.calendar_source}))};
    pkg.batch_id = "backup-" + crypto.randomUUID();
    pkg.payload_sha256 = await sha256(stableJson({schema_version:pkg.schema_version,environment:pkg.environment,account:pkg.account,sessions:pkg.sessions}));
    await env.DB.prepare("INSERT INTO paper_backups(backup_id,account_id,payload_sha256,payload_json,created_at) VALUES(?,?,?,?,?)").bind(pkg.batch_id,accountId,pkg.payload_sha256,JSON.stringify(pkg),Math.floor(Date.now()/1000)).run();
    return json({ok:true,backup:pkg},200,cors(request,env));
  }
  if (url.pathname === "/api/restore" && request.method === "POST") {
    const pkg = await request.json().catch(() => null);
    try { return json(await importPaperPackage(pkg,env,{request}),200,cors(request,env)); }
    catch (error) { const code=error instanceof Error?error.message:"restore_failed"; const status=code==="data_key_rejected"?403:code==="account_already_exists"||code==="batch_id_conflict"?409:code==="paper_data_key_not_configured"?503:400; return json({error:code},status,cors(request,env)); }
  }
  if (url.pathname === "/api/overview" && request.method === "GET") {
    const account = await env.DB.prepare("SELECT account_id, initial_cash FROM paper_accounts ORDER BY created_at LIMIT 1").first();
    if (!account) return json({ connected: false, account: null, latest: null }, 200, cors(request, env));
    const latest = await env.DB.prepare("SELECT session_date, cash, market_value, total_asset, realized_pnl, unrealized_pnl, positions_json FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 1").bind(account.account_id).first();
    if (!latest) return json({ connected: true, account_id: account.account_id, latest: null }, 200, cors(request, env));
    return json({ connected: true, account_id: account.account_id, latest: { session_date: latest.session_date, cash: latest.cash, market_value: latest.market_value, total_asset: latest.total_asset, realized_pnl: latest.realized_pnl, unrealized_pnl: latest.unrealized_pnl, positions: JSON.parse(latest.positions_json) } }, 200, cors(request, env));
  }
  if (url.pathname === "/api/dashboard" && request.method === "GET") {
    const account = await env.DB.prepare("SELECT account_id, initial_cash FROM paper_accounts ORDER BY created_at, account_id LIMIT 1").first();
    const emptyTerminal = {account:null,positions:[],bars:{},drawdown_curve:[],limit_utilisation:[],allocation_by_security:[],allocation_by_strategy:[],exit_retries:[],order_timelines:{}};
    if (!account) return json({connected:false,label:"SIMULATED/PAPER",live_permission:false,freshness:"unavailable",step:null,session_date:null,cash:null,market_value:null,equity:null,exposure:null,drawdown:null,concentration:null,risk_budget_usage:null,quotes:[],bars:{},orders:[],exits:[],positions:[],equity_curve:[],terminal:emptyTerminal},200,cors(request,env));
    const latest = await env.DB.prepare("SELECT session_date,cash,market_value,total_asset,realized_pnl,unrealized_pnl,positions_json,data_source,calendar_source FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 1").bind(account.account_id).first();
    if (!latest) return json({connected:false,label:"SIMULATED/PAPER",live_permission:false,freshness:"unavailable",step:null,session_date:null,cash:null,market_value:null,equity:null,exposure:null,drawdown:null,concentration:null,risk_budget_usage:null,quotes:[],bars:{},orders:[],exits:[],positions:[],equity_curve:[],terminal:emptyTerminal},200,cors(request,env));
    const history = await env.DB.prepare("SELECT session_date,total_asset,cash,market_value FROM paper_sessions WHERE account_id=? ORDER BY session_date").bind(account.account_id).all();
    const market = await env.DB.prepare("SELECT code,price,exchange_timestamp,received_timestamp,label FROM paper_market ORDER BY code LIMIT 100").all();
    const orderRows = await env.DB.prepare("SELECT order_id,account_id,code,side,quantity,status,updated_at FROM paper_orders WHERE account_id=? ORDER BY updated_at DESC LIMIT 100").bind(account.account_id).all();
    const positions = JSON.parse(latest.positions_json);
    const quotes = (market.results || []).map(row => ({...row,name:row.code}));
    const orders = orderRows.results || [];
    const terminal = {...emptyTerminal,account:{net_liquidation:latest.total_asset,cash:latest.cash,realized_pnl:latest.realized_pnl,unrealized_pnl:latest.unrealized_pnl},positions};
    return json({connected:true,account_id:account.account_id,label:"SIMULATED/PAPER",live_permission:false,freshness:"stale",data_source:latest.data_source,calendar_source:latest.calendar_source,step:null,session_date:latest.session_date,cash:latest.cash,market_value:latest.market_value,equity:latest.total_asset,exposure:null,drawdown:null,concentration:null,risk_budget_usage:null,quotes,bars:{},orders,exits:[],positions,equity_curve:(history.results||[]).map(row=>({date:row.session_date,equity:row.total_asset})),terminal},200,cors(request,env));
  }
  if (url.pathname === "/api/exits" && request.method === "GET") {
    return json({exits:[],live_permission:false,label:"SIMULATED/PAPER"},200,cors(request,env));
  }
  if (url.pathname === "/api/sessions" && request.method === "GET") {
    const accountId = url.searchParams.get("account_id"); if (!accountId || accountId.length > 64) return json({ error: "account_id_required" }, 400, cors(request, env));
    const rows = await env.DB.prepare("SELECT session_date, cash, market_value, total_asset, realized_pnl, unrealized_pnl FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 90").bind(accountId).all();
    return json({ sessions: rows.results || [] }, 200, cors(request, env));
  }
  if (url.pathname === "/api/positions" && request.method === "GET") {
    const latest = await env.DB.prepare("SELECT account_id, session_date, positions_json FROM paper_sessions ORDER BY session_date DESC LIMIT 1").first();
    if (!latest) return json({ connected: false, positions: [], live_permission: false }, 200, cors(request, env));
    return json({ connected: true, account_id: latest.account_id, session_date: latest.session_date, positions: JSON.parse(latest.positions_json), live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/orders" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT order_id, account_id, code, side, quantity, status, updated_at FROM paper_orders ORDER BY updated_at DESC LIMIT 100").all();
    return json({ orders: rows.results || [], live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/alerts" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT alert_id, severity, message, created_at FROM paper_alerts ORDER BY created_at DESC LIMIT 100").all();
    return json({ alerts: rows.results || [], live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/reports" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT report_id, title, body, created_at FROM paper_reports ORDER BY created_at DESC LIMIT 50").all();
    return json({ reports: rows.results || [], live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/market" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT code, price, exchange_timestamp, received_timestamp, label FROM paper_market ORDER BY code LIMIT 100").all();
    return json({ quotes: rows.results || [], label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/strategies" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT strategy_id, family, status, label FROM paper_strategies ORDER BY strategy_id LIMIT 50").all();
    const catalog = [
      ["multi_factor", "genuine/blocked_on_data"],
      ["statistical_arbitrage", "approximation"],
      ["machine_learning", "genuine"],
      ["trend_momentum", "genuine"],
      ["volatility", "genuine/blocked"],
      ["portfolio_optimization", "genuine/approximation"],
      ["market_microstructure", "blocked_on_data"],
      ["adaptive_reinforcement", "genuine/approximation"]
    ].map(([family, capability]) => ({strategy_id: family, family, status: "CATALOG", capability, label: "SIMULATED/PAPER"}));
    return json({ strategies: (rows.results && rows.results.length) ? rows.results : catalog, label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/signals" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT signal_id, code, family, label, created_at FROM paper_signals ORDER BY created_at DESC LIMIT 100").all();
    return json({ signals: rows.results || [], label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/risk" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT risk_id, summary, label FROM paper_risk ORDER BY risk_id LIMIT 50").all();
    return json({ risk: rows.results || [], label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/notifications" && request.method === "GET") {
    const after = Number(url.searchParams.get("after_seq") || "0");
    if (!Number.isInteger(after) || after < 0) return json({ error: "after_seq_invalid" }, 400, cors(request, env));
    const rows = await env.DB.prepare("SELECT seq, notification_id, body, label, created_at FROM paper_notifications WHERE seq > ? ORDER BY seq LIMIT 200").bind(after).all();
    return json({ notifications: rows.results || [], label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/research" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT report_id, title, body, created_at FROM paper_reports ORDER BY created_at DESC LIMIT 50").all();
    const research = (rows.results || []).map((row) => ({...row, label: "SIMULATED/PAPER"}));
    return json({ research, label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/cash" && request.method === "GET") {
    const latest = await env.DB.prepare("SELECT cash, market_value, total_asset FROM paper_sessions ORDER BY session_date DESC LIMIT 1").first();
    const cash = latest ? [{cash: latest.cash, market_value: latest.market_value, total_asset: latest.total_asset, label: "SIMULATED/PAPER"}] : [];
    return json({ cash, label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/fills" && request.method === "GET") {
    const rows = await env.DB.prepare("SELECT order_id, code, side, quantity, status, updated_at FROM paper_orders WHERE status IN ('FILLED','PARTIAL') ORDER BY updated_at DESC LIMIT 100").all();
    const fills = (rows.results || []).map((row) => ({...row, label: "SIMULATED/PAPER"}));
    return json({ fills, label: "SIMULATED/PAPER", live_permission: false }, 200, cors(request, env));
  }
  if (url.pathname === "/api/approvals") {
    return json({
      error: "mobile_approvals_disabled",
      reason: "Mobile approvals are temporarily disabled for this release until bound to distinct per-user identities.",
      approvals_enabled: false,
      live_permission: false
    }, 403, cors(request, env));
  }
  return json({ error: "not_found" }, 404, cors(request, env));
}
export default { async fetch(request, env) { try { return await handle(request, env); } catch (error) { console.error("mobile-api-error", error instanceof Error ? error.message : "unknown"); return json({ error: "internal_error" }, 500, cors(request, env)); } } };

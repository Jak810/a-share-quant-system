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
  return { "access-control-allow-origin": origin, "access-control-allow-credentials": "false", "access-control-allow-methods": "GET,POST,OPTIONS", "access-control-allow-headers": "content-type,authorization,x-qiyun-request", "vary": "Origin" };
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
async function handle(request, env) {
  const url = new URL(request.url);
  if (request.method === "OPTIONS") { if (!originAllowed(request, env)) return new Response(null, { status: 403 }); return new Response(null, { status: 204, headers: cors(request, env) }); }
  if (url.pathname === "/health" && request.method === "GET") return json({ ok: true, service: "qiyun-mobile-api", mode: "paper-read-only" });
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
  if (url.pathname === "/api/overview" && request.method === "GET") {
    const account = await env.DB.prepare("SELECT account_id, initial_cash FROM paper_accounts ORDER BY created_at LIMIT 1").first();
    if (!account) return json({ connected: false, account: null, latest: null }, 200, cors(request, env));
    const latest = await env.DB.prepare("SELECT session_date, cash, market_value, total_asset, realized_pnl, unrealized_pnl, positions_json FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 1").bind(account.account_id).first();
    if (!latest) return json({ connected: true, account_id: account.account_id, latest: null }, 200, cors(request, env));
    return json({ connected: true, account_id: account.account_id, latest: { session_date: latest.session_date, cash: latest.cash, market_value: latest.market_value, total_asset: latest.total_asset, realized_pnl: latest.realized_pnl, unrealized_pnl: latest.unrealized_pnl, positions: JSON.parse(latest.positions_json) } }, 200, cors(request, env));
  }
  if (url.pathname === "/api/sessions" && request.method === "GET") {
    const accountId = url.searchParams.get("account_id"); if (!accountId || accountId.length > 64) return json({ error: "account_id_required" }, 400, cors(request, env));
    const rows = await env.DB.prepare("SELECT session_date, cash, market_value, total_asset, realized_pnl, unrealized_pnl FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 90").bind(accountId).all();
    return json({ sessions: rows.results || [] }, 200, cors(request, env));
  }
  return json({ error: "not_found" }, 404, cors(request, env));
}
export default { async fetch(request, env) { try { return await handle(request, env); } catch (error) { console.error("mobile-api-error", error instanceof Error ? error.message : "unknown"); return json({ error: "internal_error" }, 500, cors(request, env)); } } };

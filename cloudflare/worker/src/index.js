const COOKIE = "qiyun_session";
const SESSION_TTL_SECONDS = 60 * 60 * 24 * 7;
const ALLOWED_METHODS = "GET,POST,OPTIONS";

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers },
  });
}
function originAllowed(request, env) {
  return request.headers.get("Origin") === env.APP_ORIGIN;
}
function cors(request, env) {
  const origin = request.headers.get("Origin");
  if (!origin || origin !== env.APP_ORIGIN) return {};
  return {
    "access-control-allow-origin": origin,
    "access-control-allow-credentials": "true",
    "access-control-allow-methods": ALLOWED_METHODS,
    "access-control-allow-headers": "content-type,x-qiyun-request",
    "vary": "Origin",
  };
}
function cookieValue(request, name) {
  const raw = request.headers.get("Cookie") || "";
  for (const part of raw.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return rest.join("=");
  }
  return "";
}
async function sha256(value) {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function randomToken() {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}
async function authenticated(request, env) {
  const token = cookieValue(request, COOKIE);
  if (!token) return null;
  const row = await env.DB.prepare(
    "SELECT session_hash, expires_at FROM mobile_sessions WHERE session_hash = ?"
  ).bind(await sha256(token)).first();
  if (!row || row.expires_at <= Math.floor(Date.now() / 1000)) return null;
  return row;
}
function requireBrowserRequest(request, env) {
  return originAllowed(request, env) && request.headers.get("X-Qiyun-Request") === "1";
}
async function handle(request, env) {
  const url = new URL(request.url);
  if (request.method === "OPTIONS") {
    if (!originAllowed(request, env)) return new Response(null, { status: 403 });
    return new Response(null, { status: 204, headers: cors(request, env) });
  }
  if (url.pathname === "/health" && request.method === "GET") {
    return json({ ok: true, service: "qiyun-mobile-api", mode: "paper-read-only" });
  }
  if (!requireBrowserRequest(request, env)) return json({ error: "origin_or_request_rejected" }, 403, cors(request, env));

  if (url.pathname === "/api/login" && request.method === "POST") {
    const body = await request.json().catch(() => null);
    if (!body || typeof body.password !== "string" || body.password.length > 256) {
      return json({ error: "invalid_credentials" }, 401, cors(request, env));
    }
    const supplied = await sha256(body.password);
    const expected = await sha256(env.MOBILE_PASSWORD || "");
    if (!env.MOBILE_PASSWORD || supplied !== expected) {
      return json({ error: "invalid_credentials" }, 401, cors(request, env));
    }
    const token = randomToken();
    const expires = Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS;
    await env.DB.prepare("INSERT INTO mobile_sessions(session_hash, expires_at, created_at) VALUES(?,?,?)")
      .bind(await sha256(token), expires, Math.floor(Date.now() / 1000)).run();
    return json({ ok: true, expires_at: expires }, 200, {
      ...cors(request, env),
      "set-cookie": `${COOKIE}=${token}; Path=/; HttpOnly; Secure; SameSite=None; Max-Age=${SESSION_TTL_SECONDS}`,
    });
  }

  if (url.pathname === "/api/logout" && request.method === "POST") {
    const token = cookieValue(request, COOKIE);
    if (token) await env.DB.prepare("DELETE FROM mobile_sessions WHERE session_hash=?").bind(await sha256(token)).run();
    return json({ ok: true }, 200, {
      ...cors(request, env),
      "set-cookie": `${COOKIE}=; Path=/; HttpOnly; Secure; SameSite=None; Max-Age=0`,
    });
  }

  const session = await authenticated(request, env);
  if (!session) return json({ error: "unauthorized" }, 401, cors(request, env));

  if (url.pathname === "/api/overview" && request.method === "GET") {
    const account = await env.DB.prepare(
      "SELECT account_id, initial_cash FROM paper_accounts ORDER BY created_at LIMIT 1"
    ).first();
    if (!account) return json({ connected: false, account: null, latest: null }, 200, cors(request, env));
    const latest = await env.DB.prepare(
      "SELECT session_date, cash, market_value, total_asset, realized_pnl, unrealized_pnl, positions_json FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 1"
    ).bind(account.account_id).first();
    if (!latest) return json({ connected: true, account_id: account.account_id, latest: null }, 200, cors(request, env));
    return json({
      connected: true,
      account_id: account.account_id,
      latest: {
        session_date: latest.session_date,
        cash: latest.cash,
        market_value: latest.market_value,
        total_asset: latest.total_asset,
        realized_pnl: latest.realized_pnl,
        unrealized_pnl: latest.unrealized_pnl,
        positions: JSON.parse(latest.positions_json),
      },
    }, 200, cors(request, env));
  }

  if (url.pathname === "/api/sessions" && request.method === "GET") {
    const accountId = url.searchParams.get("account_id");
    if (!accountId || accountId.length > 64) return json({ error: "account_id_required" }, 400, cors(request, env));
    const rows = await env.DB.prepare(
      "SELECT session_date, cash, market_value, total_asset, realized_pnl, unrealized_pnl FROM paper_sessions WHERE account_id=? ORDER BY session_date DESC LIMIT 90"
    ).bind(accountId).all();
    return json({ sessions: rows.results || [] }, 200, cors(request, env));
  }

  return json({ error: "not_found" }, 404, cors(request, env));
}
export default {
  async fetch(request, env) {
    try { return await handle(request, env); }
    catch (error) {
      console.error("mobile-api-error", error instanceof Error ? error.message : "unknown");
      return json({ error: "internal_error" }, 500, cors(request, env));
    }
  },
};
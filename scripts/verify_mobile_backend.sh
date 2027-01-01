#!/usr/bin/env bash
# Authenticated and unauthenticated verification for Qiyun Cloudflare mobile backend.
# Reads QIYUN_MOBILE_API_URL and QIYUN_MOBILE_PASSWORD from environment variables.
# Never prints passwords or session tokens.
set -euo pipefail

API_URL="${QIYUN_MOBILE_API_URL:-}"
PASSWORD="${QIYUN_MOBILE_PASSWORD:-}"
APP_ORIGIN="${QIYUN_APP_ORIGIN:-https://jak810.github.io}"
ALLOW_LOCALHOST="${QIYUN_ALLOW_LOCALHOST_TEST:-0}"

if [[ -z "$API_URL" || -z "$PASSWORD" ]]; then
  echo "Usage: QIYUN_MOBILE_API_URL=https://<worker>.workers.dev QIYUN_MOBILE_PASSWORD=<secret> $0" >&2
  exit 2
fi

API_URL="${API_URL%/}"
if [[ "$ALLOW_LOCALHOST" != "1" ]]; then
  if [[ ! "$API_URL" =~ ^https://[A-Za-z0-9.-]+\.workers\.dev$ ]]; then
    echo "Refusing non-workers.dev HTTPS URL: $API_URL" >&2
    exit 2
  fi
fi

TOKEN=""
cleanup() {
  if [[ -n "$TOKEN" ]]; then
    curl -sS -o /dev/null -X POST \
      -H "Origin: $APP_ORIGIN" \
      -H "X-Qiyun-Request: 1" \
      -H "Authorization: Bearer $TOKEN" \
      "$API_URL/api/logout" || true
    TOKEN=""
  fi
}
trap cleanup EXIT

req() {
  local method="$1" path="$2" origin="$3" auth="$4" body="${5:-}"
  local tmp
  tmp="$(mktemp)"
  local -a args=(-sS -o "$tmp" -w "%{http_code}" -X "$method" -H "Origin: $origin" -H "X-Qiyun-Request: 1")
  if [[ -n "$auth" ]]; then
    args+=(-H "Authorization: Bearer $auth")
  fi
  if [[ -n "$body" ]]; then
    args+=(-H "Content-Type: application/json" --data-binary "$body")
  fi
  local code
  code="$(curl "${args[@]}" "$API_URL$path")"
  RESP_STATUS="$code"
  RESP_BODY="$(cat "$tmp")"
  rm -f "$tmp"
}

assert_status() {
  local label="$1" expected="$2"
  if [[ "$RESP_STATUS" != "$expected" ]]; then
    echo "FAIL [$label]: expected HTTP $expected, got HTTP $RESP_STATUS" >&2
    exit 1
  fi
  echo "PASS [$label]: HTTP $RESP_STATUS"
}

assert_json() {
  local label="$1" expr="$2"
  if ! RESP_BODY="$RESP_BODY" python3 - "$expr" <<'PY'
import json, os, sys
data = json.loads(os.environ["RESP_BODY"])
expr = sys.argv[1]
ok = eval(expr, {"__builtins__": {"isinstance": isinstance, "list": list, "set": set, "bool": bool}}, {"d": data})
if not ok:
    raise SystemExit(1)
PY
  then
    echo "FAIL [$label]: JSON assertion failed ($expr)" >&2
    exit 1
  fi
  echo "PASS [$label]: JSON verified"
}

# 1. Unauthenticated /health
req GET /health "$APP_ORIGIN" ""
assert_status "GET /health" 200
assert_json "GET /health" 'd.get("ok") is True and d.get("mode") == "paper-read-only" and d.get("live_permission") is False and d.get("approvals_enabled") is False and {"/api/positions","/api/orders","/api/alerts","/api/reports"} <= set(d.get("endpoints", []))'

# 2. Unauthenticated 401 with valid Origin, 403 with foreign Origin
for path in /api/overview /api/positions /api/orders /api/alerts /api/reports /api/approvals; do
  req GET "$path" "$APP_ORIGIN" ""
  assert_status "unauth valid-origin GET $path" 401
  req GET "$path" "https://foreign-origin.invalid" ""
  assert_status "unauth foreign-origin GET $path" 403
done
req POST /api/approvals "$APP_ORIGIN" "" '{}'
assert_status "unauth valid-origin POST /api/approvals" 401

# 3. Authenticated login (password passed via stdin to python -> curl, never echoed)
LOGIN_TMP="$(mktemp)"
LOGIN_CODE="$(QIYUN_PW="$PASSWORD" python3 -c 'import json,os,sys; sys.stdout.write(json.dumps({"password": os.environ["QIYUN_PW"]}))' | curl -sS -o "$LOGIN_TMP" -w "%{http_code}" -X POST -H "Origin: $APP_ORIGIN" -H "X-Qiyun-Request: 1" -H "Content-Type: application/json" --data-binary @- "$API_URL/api/login")"
if [[ "$LOGIN_CODE" != "200" ]]; then
  rm -f "$LOGIN_TMP"
  echo "FAIL [POST /api/login]: expected HTTP 200, got HTTP $LOGIN_CODE" >&2
  exit 1
fi
TOKEN="$(python3 - "$LOGIN_TMP" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
tok = data.get("token", "")
if not isinstance(tok, str) or len(tok) != 64:
    raise SystemExit(1)
print(tok, end="")
PY
)"
rm -f "$LOGIN_TMP"
echo "PASS [POST /api/login]: HTTP 200 (token held in memory, not printed)"

# 4. Authenticated read-only endpoints
req GET /api/overview "$APP_ORIGIN" "$TOKEN"
assert_status "GET /api/overview" 200

req GET /api/positions "$APP_ORIGIN" "$TOKEN"
assert_status "GET /api/positions" 200
assert_json "GET /api/positions" 'isinstance(d.get("positions"), list) and d.get("live_permission") is False'

req GET /api/orders "$APP_ORIGIN" "$TOKEN"
assert_status "GET /api/orders" 200
assert_json "GET /api/orders" 'isinstance(d.get("orders"), list) and d.get("live_permission") is False'

req GET /api/alerts "$APP_ORIGIN" "$TOKEN"
assert_status "GET /api/alerts" 200
assert_json "GET /api/alerts" 'isinstance(d.get("alerts"), list) and d.get("live_permission") is False'

req GET /api/reports "$APP_ORIGIN" "$TOKEN"
assert_status "GET /api/reports" 200
assert_json "GET /api/reports" 'isinstance(d.get("reports"), list) and d.get("live_permission") is False'

# 5. Approvals must be disabled (403 mobile_approvals_disabled, live_permission: false)
DIGEST="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
req GET "/api/approvals?request_sha256=$DIGEST" "$APP_ORIGIN" "$TOKEN"
assert_status "GET /api/approvals disabled" 403
assert_json "GET /api/approvals disabled" 'd.get("error") == "mobile_approvals_disabled" and d.get("approvals_enabled") is False and d.get("live_permission") is False'

req POST /api/approvals "$APP_ORIGIN" "$TOKEN" "{"request_sha256":"$DIGEST","approver_id":"owner-1"}"
assert_status "POST /api/approvals disabled" 403
assert_json "POST /api/approvals disabled" 'd.get("error") == "mobile_approvals_disabled" and d.get("approvals_enabled") is False and d.get("live_permission") is False'

req POST /api/approvals "$APP_ORIGIN" "$TOKEN" "{"request_sha256":"$DIGEST","approver_id":"owner-1","enable_live":true,"live":true}"
assert_status "POST /api/approvals enable_live rejected" 403
assert_json "POST /api/approvals enable_live rejected" 'd.get("approvals_enabled") is False and d.get("live_permission") is False'

# 6. Logout and confirm token is invalidated
OLD_TOKEN="$TOKEN"
req POST /api/logout "$APP_ORIGIN" "$OLD_TOKEN"
assert_status "POST /api/logout" 200
TOKEN=""

req GET /api/positions "$APP_ORIGIN" "$OLD_TOKEN"
assert_status "post-logout token rejected" 401

echo "ALL MOBILE BACKEND VERIFICATION CHECKS PASSED (PAPER-only, live_permission=false, approvals disabled)."

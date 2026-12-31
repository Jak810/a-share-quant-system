#!/usr/bin/env bash
# Self-contained local acceptance runner for the PR #34 F1-F8 release candidate.
# Does not push, merge, deploy, or change GitHub settings.
set -u
set -o pipefail

RC_DIR="/workspace/qiyun-release/release-candidate"
PATCH="$RC_DIR/0001-pr34-release-blockers-f1-f8.patch"
EXPECTED_PATCH_SHA="24de8d87e34759c8fb5d400cffaebd2defdfd371a48ecb34d6ce974c1ad43e69"
BASE_SHA="77bdba5abe04376160d40b4980ed172e285eb48f"
REPO_URL="https://github.com/Jak810/a-share-quant-system.git"
LOG_DIR="$RC_DIR/logs"
LOG="$LOG_DIR/FINAL_ACCEPTANCE.log"
SW_REPEAT_N=10
PLAYWRIGHT_MODULE_DEFAULT="/usr/local/lib/pnpm/5/.pnpm/playwright-core@1.59.1/node_modules/playwright-core"

mkdir -p "$LOG_DIR"
exec > >(tee "$LOG") 2>&1

WORKDIR="$(mktemp -d /tmp/qiyun-final-acceptance-XXXXXX)"
HELPERS="$WORKDIR/helpers"
CLONE="$WORKDIR/repo"
VENV="$WORKDIR/venv"
mkdir -p "$HELPERS"

RESULTS_FILE="$WORKDIR/results.tsv"
: > "$RESULTS_FILE"
OVERALL=0
RESULT_HEAD=""
PATCH_SHA=""

ts() { date '+%Y-%m-%d %H:%M:%S %z'; }

record() {
  local step="$1" code="$2" result="$3" counts="$4"
  printf '%s\t%s\t%s\t%s\n' "$step" "$code" "$result" "$counts" >> "$RESULTS_FILE"
  if [[ "$code" != "0" ]]; then
    OVERALL=1
  fi
}

run_step() {
  local step="$1"
  shift
  echo
  echo "================================================================"
  echo "STEP: $step"
  echo "TIME: $(ts)"
  echo "COMMAND: $*"
  echo "----------------------------------------------------------------"
  set +e
  "$@"
  local code=$?
  set -e
  echo "exit=$code"
  local result="FAIL"
  if [[ "$code" == "0" ]]; then
    result="PASS"
  fi
  record "$step" "$code" "$result" "-"
  return 0
}

echo "PR #34 final local acceptance"
echo "Started: $(ts)"
echo "Patch path: $PATCH"
echo "Expected patch SHA-256: $EXPECTED_PATCH_SHA"
echo "Base commit: $BASE_SHA"
echo "Work directory: $WORKDIR"
echo
echo "Machine and tool versions:"
uname -a
echo "git: $(git --version)"
echo "node: $(node --version)"
echo "google-chrome: $(google-chrome --version 2>/dev/null || echo unavailable)"
echo "uv: $(uv --version 2>/dev/null || echo unavailable)"
echo "bash: $BASH_VERSION"

cat > "$HELPERS/static_audit.py" <<'PY'
import ast
from collections import Counter
from pathlib import Path

root = Path("backend/qiyun")
if not root.is_dir():
    raise SystemExit("backend/qiyun not found")
files = sorted(root.rglob("*.py"))
totals = Counter()
findings = []
for path in files:
    source = path.read_text(encoding="utf-8")
    totals["lines"] += len(source.splitlines())
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        findings.append(f"SYNTAX ERROR {path}:{exc.lineno}: {exc.msg}")
        continue
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            totals["functions"] += 1
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                findings.append(f"Possible empty function: {path}:{node.lineno} {node.name}")
        elif isinstance(node, ast.ClassDef):
            totals["classes"] += 1
    for number, line in enumerate(source.splitlines(), 1):
        if any(tag in line.upper() for tag in ("TODO", "FIXME", "NOT IMPLEMENTED")):
            findings.append(f"Marker {path}:{number}: {line.strip()[:180]}")
print(f"Static audit: files={len(files)} lines={totals['lines']} functions={totals['functions']} classes={totals['classes']} findings={len(findings)}")
for item in findings:
    print(item)
if findings:
    raise SystemExit(1)
PY

cat > "$HELPERS/mobile_inline.py" <<'PY'
from pathlib import Path
import re

html = Path("mobile/index.html").read_text()
scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
assert scripts, "mobile page script not found"
Path("/tmp/mobile-inline.js").write_text("\n".join(scripts))
assert "localStorage" not in html and "sessionStorage" not in html
print("mobile inline script extracted")
PY

cat > "$HELPERS/d1_schema.py" <<'PY'
import sqlite3
from pathlib import Path

db = sqlite3.connect(":memory:")
for migration in sorted(Path("cloudflare/worker/migrations").glob("*.sql")):
    db.executescript(migration.read_text())
tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
expected = {"mobile_sessions", "mobile_login_attempts", "paper_accounts", "paper_sessions", "paper_import_batches", "paper_backups"}
assert expected <= tables, (expected, tables)
db.execute("INSERT INTO paper_accounts VALUES ('paper-test', 100000, '2026-12-25')")
db.execute("INSERT INTO paper_sessions VALUES ('paper-test','2026-12-25',100000,0,100000,0,0,'{}','a','b','c')")
assert db.execute("SELECT total_asset FROM paper_sessions").fetchone()[0] == 100000
db.execute("INSERT INTO mobile_login_attempts VALUES ('ip-hash', 1000, 1)")
db.execute("UPDATE mobile_login_attempts SET attempts=attempts+1 WHERE ip_hash='ip-hash'")
assert db.execute("SELECT attempts FROM mobile_login_attempts WHERE ip_hash='ip-hash'").fetchone()[0] == 2
print("D1 migrations and schema smoke tests passed")
print("tables:", sorted(tables))
PY

echo
echo "================================================================"
echo "STEP: assert patch SHA-256"
echo "TIME: $(ts)"
echo "COMMAND: sha256sum $PATCH"
set +e
PATCH_SHA="$(sha256sum "$PATCH" | awk '{print $1}')"
sha_code=$?
set -e
echo "$PATCH_SHA  $PATCH"
if [[ "$sha_code" != "0" || "$PATCH_SHA" != "$EXPECTED_PATCH_SHA" ]]; then
  echo "ABORT: patch SHA-256 mismatch or unreadable"
  echo "exit=1"
  record "assert patch SHA-256" "1" "FAIL" "$PATCH_SHA"
  echo "OVERALL: FAIL"
  exit 1
fi
echo "exit=0"
record "assert patch SHA-256" "0" "PASS" "$PATCH_SHA"

run_step "fresh git clone" git clone --no-checkout "$REPO_URL" "$CLONE"

echo
echo "================================================================"
echo "STEP: checkout and assert base HEAD"
echo "TIME: $(ts)"
echo "COMMAND: git -C $CLONE checkout --detach $BASE_SHA && git -C $CLONE rev-parse HEAD"
set +e
git -C "$CLONE" checkout --detach "$BASE_SHA"
checkout_code=$?
HEAD_NOW="$(git -C "$CLONE" rev-parse HEAD 2>/dev/null || true)"
set -e
echo "HEAD=$HEAD_NOW"
if [[ "$checkout_code" != "0" || "$HEAD_NOW" != "$BASE_SHA" ]]; then
  echo "ABORT: checkout did not land on $BASE_SHA"
  echo "exit=1"
  record "checkout and assert base HEAD" "1" "FAIL" "$HEAD_NOW"
  echo "OVERALL: FAIL"
  exit 1
fi
git -C "$CLONE" remote set-url --push origin DISABLED
echo "exit=0"
record "checkout and assert base HEAD" "0" "PASS" "$HEAD_NOW"

run_step "git apply --check" git -C "$CLONE" apply --check "$PATCH"

echo
echo "================================================================"
echo "STEP: git am --3way"
echo "TIME: $(ts)"
echo "COMMAND: git -C $CLONE -c user.name=Qiyun-Local-Acceptance -c user.email=acceptance@local.invalid -c commit.gpgsign=false am --3way $PATCH"
set +e
git -C "$CLONE" -c user.name="Qiyun Local Acceptance" -c user.email="acceptance@local.invalid" -c commit.gpgsign=false am --3way "$PATCH"
am_code=$?
set -e
RESULT_HEAD="$(git -C "$CLONE" rev-parse HEAD 2>/dev/null || true)"
echo "resulting HEAD=$RESULT_HEAD"
echo "exit=$am_code"
if [[ "$am_code" == "0" ]]; then
  record "git am --3way" "0" "PASS" "$RESULT_HEAD"
else
  record "git am --3way" "$am_code" "FAIL" "$RESULT_HEAD"
fi

echo
echo "================================================================"
echo "STEP: record diffstat"
echo "TIME: $(ts)"
echo "COMMAND: git -C $CLONE diff --stat $BASE_SHA..HEAD"
set +e
git -C "$CLONE" diff --stat "$BASE_SHA"..HEAD
diff_code=$?
set -e
echo "exit=$diff_code"
if [[ "$diff_code" == "0" ]]; then
  record "record diffstat" "0" "PASS" "-"
else
  record "record diffstat" "$diff_code" "FAIL" "-"
fi

echo
echo "================================================================"
echo "STEP: fresh Python 3.11.18 venv and pinned lock install"
echo "TIME: $(ts)"
echo "COMMAND: uv venv --python 3.11.18 $VENV && uv pip install --python $VENV/bin/python -r requirements-ci-py311.lock"
set +e
uv venv --python 3.11.18 "$VENV"
venv_code=$?
if [[ "$venv_code" == "0" ]]; then
  uv pip install --python "$VENV/bin/python" -r "$CLONE/requirements-ci-py311.lock"
  venv_code=$?
fi
set -e
"$VENV/bin/python" --version || true
echo "exit=$venv_code"
if [[ "$venv_code" == "0" ]]; then
  record "fresh Python 3.11.18 venv and lock install" "0" "PASS" "-"
else
  record "fresh Python 3.11.18 venv and lock install" "$venv_code" "FAIL" "-"
fi

PY="$VENV/bin/python"
export PLAYWRIGHT_MODULE="${PLAYWRIGHT_MODULE:-$PLAYWRIGHT_MODULE_DEFAULT}"
export CHROME_PATH="${CHROME_PATH:-/usr/bin/google-chrome}"

cd "$CLONE"

run_step "pip check" "$PY" -m pip check
run_step "pip-audit --local" "$VENV/bin/pip-audit" --local

echo
echo "================================================================"
echo "STEP: full backend unittest discovery"
echo "TIME: $(ts)"
echo "COMMAND: PYTHONPATH=backend:backend/tests $PY -W error::ResourceWarning -m unittest discover -s backend/tests -v"
set +e
PYTHONPATH=backend:backend/tests "$PY" -W error::ResourceWarning -m unittest discover -s backend/tests -v
ut_code=$?
set -e
echo "exit=$ut_code"
UT_COUNTS="$(grep -E '^Ran [0-9]+ tests' "$LOG" | tail -n 1 || true)"
if [[ "$ut_code" == "0" ]]; then
  record "full backend unittest discovery" "0" "PASS" "$UT_COUNTS"
else
  record "full backend unittest discovery" "$ut_code" "FAIL" "$UT_COUNTS"
fi

run_step "compileall backend" "$PY" -m compileall -q backend
run_step "static audit" "$PY" "$HELPERS/static_audit.py"
run_step "PAPER safety gate" "$PY" scripts/check_mobile_paper_safety.py
run_step "scripts py_compile" "$PY" -m py_compile scripts/rollback_mobile_frontend.py scripts/check_mobile_paper_safety.py
run_step "verify_mobile_backend.sh syntax" bash -n scripts/verify_mobile_backend.sh
run_step "Worker JavaScript syntax" node --check cloudflare/worker/src/index.js
run_step "service worker JavaScript syntax" node --check mobile/sw.js

echo
echo "================================================================"
echo "STEP: mobile page inline JavaScript syntax"
echo "TIME: $(ts)"
echo "COMMAND: $PY $HELPERS/mobile_inline.py && node --check /tmp/mobile-inline.js"
set +e
"$PY" "$HELPERS/mobile_inline.py"
inline_code=$?
if [[ "$inline_code" == "0" ]]; then
  node --check /tmp/mobile-inline.js
  inline_code=$?
fi
set -e
echo "exit=$inline_code"
if [[ "$inline_code" == "0" ]]; then
  record "mobile page inline JavaScript syntax" "0" "PASS" "-"
else
  record "mobile page inline JavaScript syntax" "$inline_code" "FAIL" "-"
fi

run_step "D1 migrations and schema smoke" "$PY" "$HELPERS/d1_schema.py"

echo
echo "================================================================"
echo "STEP: mobile PWA static build validation"
echo "TIME: $(ts)"
echo "COMMAND: test -s mobile files && json.tool manifest && grep serviceWorker.register && grep brand && safety gate"
set +e
test -s mobile/index.html && test -s mobile/manifest.webmanifest && test -s mobile/sw.js
pwa_code=$?
if [[ "$pwa_code" == "0" ]]; then
  "$PY" -m json.tool mobile/manifest.webmanifest >/dev/null
  pwa_code=$?
fi
if [[ "$pwa_code" == "0" ]]; then
  grep -q 'serviceWorker.register' mobile/index.html
  pwa_code=$?
fi
if [[ "$pwa_code" == "0" ]]; then
  grep -q '启运量化' mobile/index.html
  pwa_code=$?
fi
if [[ "$pwa_code" == "0" ]]; then
  "$PY" scripts/check_mobile_paper_safety.py
  pwa_code=$?
fi
set -e
echo "exit=$pwa_code"
if [[ "$pwa_code" == "0" ]]; then
  record "mobile PWA static build validation" "0" "PASS" "-"
else
  record "mobile PWA static build validation" "$pwa_code" "FAIL" "-"
fi

run_counted() {
  local step="$1"
  shift
  echo
  echo "================================================================"
  echo "STEP: $step"
  echo "TIME: $(ts)"
  echo "COMMAND: $*"
  echo "----------------------------------------------------------------"
  local out
  out="$(mktemp)"
  set +e
  "$@" > "$out" 2>&1
  local code=$?
  set -e
  cat "$out"
  echo "exit=$code"
  local counts
  counts="$(grep -E '^(ℹ|#) (tests|pass|fail|cancelled|skipped) ' "$out" | tr '\n' ' ' || true)"
  local result="FAIL"
  if [[ "$code" == "0" ]]; then
    result="PASS"
  fi
  record "$step" "$code" "$result" "$counts"
  rm -f "$out"
}

run_counted "worker tests" node --test tests/mobile_pwa/worker.test.cjs
run_counted "mobile UI tests" node --test tests/mobile_pwa/mobile-ui.test.cjs
run_counted "service-worker tests" node --test tests/mobile_pwa/service-worker.test.cjs

echo
echo "================================================================"
echo "STEP: service-worker suite repeated $SW_REPEAT_N times"
echo "TIME: $(ts)"
echo "COMMAND: node --test tests/mobile_pwa/service-worker.test.cjs  (x$SW_REPEAT_N)"
sw_pass=0
sw_fail=0
for i in $(seq 1 "$SW_REPEAT_N"); do
  set +e
  out="$(node --test tests/mobile_pwa/service-worker.test.cjs 2>&1)"
  code=$?
  set -e
  summary="$(printf '%s\n' "$out" | grep -E '^(ℹ|#) (tests|pass|fail) ' | tr '\n' ' ' || true)"
  if [[ "$code" == "0" ]]; then
    sw_pass=$((sw_pass + 1))
    echo "repeat $i: PASS exit=$code $summary"
  else
    sw_fail=$((sw_fail + 1))
    echo "repeat $i: FAIL exit=$code $summary"
    printf '%s\n' "$out"
  fi
done
echo "repeat summary: pass=$sw_pass fail=$sw_fail of $SW_REPEAT_N"
if [[ "$sw_fail" == "0" && "$sw_pass" == "$SW_REPEAT_N" ]]; then
  echo "exit=0"
  record "service-worker suite repeated ${SW_REPEAT_N} times" "0" "PASS" "pass=$sw_pass fail=$sw_fail"
else
  echo "exit=1"
  record "service-worker suite repeated ${SW_REPEAT_N} times" "1" "FAIL" "pass=$sw_pass fail=$sw_fail"
fi

echo
echo "================================================================"
echo "SUMMARY"
echo "TIME: $(ts)"
echo "Patch SHA-256: $PATCH_SHA"
echo "Base commit: $BASE_SHA"
echo "Resulting commit SHA: $RESULT_HEAD"
echo
printf '%-52s %-6s %-6s %s\n' "STEP" "EXIT" "RESULT" "COUNTS"
printf '%-52s %-6s %-6s %s\n' "----" "----" "------" "------"
while IFS=$'\t' read -r step code result counts; do
  printf '%-52s %-6s %-6s %s\n' "$step" "$code" "$result" "$counts"
done < "$RESULTS_FILE"
echo
if [[ "$OVERALL" == "0" ]]; then
  echo "OVERALL: PASS"
else
  echo "OVERALL: FAIL"
fi
echo "Patch SHA-256: $PATCH_SHA"
echo "Resulting commit SHA: $RESULT_HEAD"
echo "Finished: $(ts)"
echo "Work directory retained at: $WORKDIR"
exit "$OVERALL"

#!/usr/bin/env python3
"""CI safety gate for Qiyun mobile frontend and Cloudflare Worker.

Enforces PAPER-only operation, live_permission: false, disabled mobile approvals,
no unescaped innerHTML, no browser storage of credentials, and network-first SW.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
WORKER = (ROOT / "cloudflare" / "worker" / "src" / "index.js").read_text(encoding="utf-8")
HTML = (ROOT / "mobile" / "index.html").read_text(encoding="utf-8")
SW = (ROOT / "mobile" / "sw.js").read_text(encoding="utf-8")

errors = []

def require(cond, msg):
    if not cond:
        errors.append(msg)

# PAPER-only / live_permission: false
for name, text in (("worker", WORKER), ("mobile/index.html", HTML), ("mobile/sw.js", SW)):
    require(not re.search(r"""["']?live_permission["']?\s*:\s*true\b""", text, flags=re.I),
            f"{name} must not contain live_permission: true")

for forbidden_route in ("/api/broker", "/api/live", "/api/trade", "/api/short", "/api/options"):
    require(forbidden_route not in WORKER, f"worker must not expose forbidden route {forbidden_route}")

require('mode: "paper-read-only"' in WORKER, "worker /health must report mode: paper-read-only")
require("live_permission: false" in WORKER, "worker must explicitly enforce live_permission: false")
require('error: "mobile_approvals_disabled"' in WORKER, "worker /api/approvals must be disabled for this release")
require("approvals_enabled: false" in WORKER, "worker must report approvals_enabled: false")
require("INSERT OR IGNORE INTO paper_approvals" not in WORKER, "worker must not write to paper_approvals while disabled")
require("dual_approval_complete" not in WORKER, "worker must not emit dual_approval_complete while disabled")

# Frontend XSS, storage, approvals disabled, and resilience
require("innerHTML" not in HTML, "mobile/index.html must not use innerHTML")
require("localStorage" not in HTML and "sessionStorage" not in HTML, "mobile/index.html must not use Web Storage")
require('id="approve"' not in HTML and "/api/approvals" not in HTML, "mobile/index.html must not expose approval submission UI")
require("updateViaCache" in HTML, "mobile/index.html must register SW with updateViaCache: none")
require('id="build-version"' in HTML, "mobile/index.html must display a visible build version marker")

# Service worker caching strategy
require('const CACHE = "qiyun-mobile-v1"' not in SW and 'const CACHE="qiyun-mobile-v1"' not in SW,
        "mobile/sw.js must not use legacy cache-first qiyun-mobile-v1")
require("networkFirst" in SW, "mobile/sw.js must implement network-first strategy")

if errors:
    for item in errors:
        print("SAFETY GATE FAIL:", item, file=sys.stderr)
    sys.exit(1)

print("Mobile PAPER-only safety gate passed (live_permission: false, approvals disabled, no innerHTML, network-first SW).")

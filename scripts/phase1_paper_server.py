#!/usr/bin/env python3
"""Local PAPER engine server. Synthetic data only. No broker and no live orders."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qiyun.paper_engine import PaperEngine

HOST = "127.0.0.1"
PORT = int(os.environ.get("QIYUN_DEMO_PORT", "8788"))
STATE = Path(os.environ.get("QIYUN_ENGINE_DIR", "/tmp/qiyun-paper-engine"))
TOKEN = "d" * 64
TZ = timezone(timedelta(hours=8))
ENGINE = PaperEngine(STATE, policy_path=ROOT / "config" / "risk.paper.json")
MOBILE = ROOT / "mobile"


def loop() -> None:
    while True:
        try:
            ENGINE.step(datetime.now(TZ))
        except Exception as exc:
            print("engine-step-failed", exc, flush=True)
        time.sleep(1.0)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, status, body, content_type="application/json"):
        payload = body if isinstance(body, (bytes, str)) else json.dumps(body)
        if isinstance(payload, str):
            payload = payload.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "content-type,authorization,x-qiyun-request")
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/login":
            return self._send(200, {"ok": True, "token": TOKEN, "expires_at": 9999999999})
        if path == "/api/logout":
            return self._send(200, {"ok": True})
        if path == "/api/approvals":
            return self._send(403, {"error": "mobile_approvals_disabled", "live_permission": False})
        self._send(404, {"error": "not_found"})

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if parsed.path == "/api/approvals":
                return self._send(403, {"error": "mobile_approvals_disabled", "live_permission": False})
            auth = self.headers.get("Authorization", "")
            if auth != "Bearer " + TOKEN:
                return self._send(401, {"error": "unauthorized"})
            snap = ENGINE.snapshot()
            if parsed.path == "/api/dashboard":
                return self._send(200, snap)
            if parsed.path == "/api/overview":
                return self._send(200, {"connected": True, "account_id": "china-paper", "latest": {
                    "session_date": datetime.now(TZ).date().isoformat(), "cash": snap["cash"],
                    "market_value": snap["market_value"], "total_asset": snap["equity"],
                    "positions": snap["positions"],
                }})
            mapping = {
                "/api/market": {"quotes": snap["quotes"], "bars": snap["bars"], "freshness": snap["freshness"], "label": snap["label"], "live_permission": False},
                "/api/strategies": {"strategies": snap["strategies"], "live_permission": False},
                "/api/signals": {"signals": snap["signals"], "live_permission": False},
                "/api/risk": {"risk": [{"summary": "exposure", "usage": snap["risk_budget_usage"], "limit": 1, "label": "SIMULATED/PAPER"}], "live_permission": False},
                "/api/positions": {"positions": snap["positions"], "live_permission": False},
                "/api/orders": {"orders": snap["orders"], "live_permission": False},
                "/api/fills": {"fills": snap["fills"], "live_permission": False},
                "/api/cash": {"cash": [{"cash": snap["cash"], "market_value": snap["market_value"], "label": "SIMULATED/PAPER"}], "live_permission": False},
                "/api/alerts": {"alerts": snap["alerts"], "live_permission": False},
                "/api/reports": {"reports": [{"title": "SIMULATED/PAPER engine report", "label": "SIMULATED/PAPER"}], "live_permission": False},
                "/api/research": {"research": [{"title": "SIMULATED/PAPER engine report", "label": "SIMULATED/PAPER"}], "live_permission": False},
                "/api/exits": {"exits": snap["exits"], "live_permission": False},
            }
            if parsed.path == "/api/notifications":
                after = int(parse_qs(parsed.query).get("after_seq", ["0"])[0])
                notes = [row for row in snap["notifications"] if int(row["seq"]) > after]
                return self._send(200, {"notifications": notes, "live_permission": False})
            if parsed.path in mapping:
                return self._send(200, mapping[parsed.path])
            return self._send(404, {"error": "not_found"})
        name = "index.html" if parsed.path in {"/", "/index.html"} else parsed.path.lstrip("/")
        target = (MOBILE / name).resolve()
        if not str(target).startswith(str(MOBILE.resolve())) or not target.is_file():
            return self._send(404, b"missing", "text/plain")
        kind = "text/html; charset=utf-8" if target.suffix == ".html" else "application/javascript" if target.suffix == ".js" else "application/octet-stream"
        self._send(200, target.read_bytes(), kind)


def main() -> None:
    ENGINE.step(datetime.now(TZ))
    threading.Thread(target=loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"SIMULATED/PAPER engine http://{HOST}:{PORT}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()

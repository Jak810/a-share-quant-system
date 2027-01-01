#!/usr/bin/env python3
"""Export an existing PAPER ledger and securely sync it to the Qiyun Worker.

Credentials are read only from environment variables. The script never writes
credentials or bearer tokens to disk and never connects to a broker.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qiyun.paper_account_store import SQLitePaperAccount  # noqa: E402


def _secret(name: str) -> str:
    """Read a secret from either its environment value or a systemd credential file."""
    direct = os.environ.get(name, "")
    file_path = os.environ.get(name + "_FILE", "")
    if direct and file_path:
        raise SystemExit(f"Configure only one of {name} or {name}_FILE")
    if file_path:
        try:
            return Path(file_path).read_text(encoding="utf-8").rstrip("\r\n")
        except OSError:
            raise SystemExit(f"Could not read configured credential file for {name}") from None
    return direct


def _post_json(url: str, body: dict, headers: dict) -> dict:
    request = Request(
        url,
        data=json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8"))
            code = detail.get("error", "http_error")
        except Exception:
            code = "http_error"
        raise RuntimeError(f"Worker rejected PAPER sync: HTTP {exc.code} ({code})") from None
    except URLError as exc:
        raise RuntimeError(f"Worker connection failed: {type(exc.reason).__name__}") from None
    if not isinstance(payload, dict):
        raise RuntimeError("Worker returned an invalid response")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to the local PAPER account SQLite database")
    parser.add_argument("--account-id", required=True, help="Existing PAPER account identifier")
    parser.add_argument("--max-sessions", type=int, default=90, choices=range(1, 91))
    args = parser.parse_args()

    api = os.environ.get("QIYUN_PAPER_API_URL", "").rstrip("/")
    origin = os.environ.get("QIYUN_PAPER_ORIGIN", "").rstrip("/")
    password = _secret("QIYUN_MOBILE_PASSWORD")
    data_key = _secret("QIYUN_PAPER_DATA_KEY")
    api_parts = urlsplit(api)
    origin_parts = urlsplit(origin)
    if api_parts.scheme != "https" or not api_parts.netloc or api_parts.path or api_parts.query or api_parts.fragment:
        raise SystemExit("QIYUN_PAPER_API_URL must be an HTTPS Worker base URL")
    if origin_parts.scheme != "https" or not origin_parts.netloc or origin_parts.path not in ("", "/") or origin_parts.query or origin_parts.fragment:
        raise SystemExit("QIYUN_PAPER_ORIGIN must be the HTTPS PWA origin")
    if len(password) < 24 or len(data_key) < 32:
        raise SystemExit("Required credentials are missing or below the configured minimum length")

    package = SQLitePaperAccount(args.db).export_package(
        args.account_id, max_sessions=args.max_sessions
    )
    common = {"Origin": origin, "X-Qiyun-Request": "1"}
    login = _post_json(api + "/api/login", {"password": password}, common)
    token = login.get("token")
    if not isinstance(token, str) or re.fullmatch(r"[a-f0-9]{64}", token) is None:
        raise SystemExit("Worker login did not return a valid session token")
    session_headers = {**common, "Authorization": "Bearer " + token}
    sync_failed = False
    try:
        result = _post_json(api + "/api/sync", package, {
            **session_headers,
            "X-Qiyun-Data-Key": data_key,
        })
        if result.get("ok") is not True:
            raise SystemExit("Worker did not confirm PAPER sync")
    except BaseException:
        sync_failed = True
        raise
    finally:
        # Revoke the short-lived bearer token immediately after the sync attempt.
        # Do not mask the primary sync error if logout also encounters a network error.
        try:
            _post_json(api + "/api/logout", {}, session_headers)
        except Exception:
            if not sync_failed:
                raise RuntimeError("PAPER sync completed but session revocation could not be confirmed") from None
    print(json.dumps({
        "ok": True,
        "environment": "PAPER",
        "account_id": package["account"]["account_id"],
        "sessions_in_package": len(package["sessions"]),
        "inserted_sessions": result.get("inserted_sessions", 0),
        "idempotent": bool(result.get("idempotent")),
        "batch_id": package["batch_id"],
        "payload_sha256": package["payload_sha256"],
        "live_permission": False,
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

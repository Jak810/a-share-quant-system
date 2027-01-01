#!/usr/bin/env python3
"""Export an existing local PAPER ledger into the Cloudflare import schema.

This command is intentionally offline: it never reads credentials or performs
network requests. The resulting file contains account data and must be handled
as sensitive operational data.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from qiyun.paper_account_store import SQLitePaperAccount  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to the local PAPER account SQLite database")
    parser.add_argument("--account-id", required=True, help="Existing PAPER account identifier")
    parser.add_argument("--output", required=True, help="Destination JSON package path")
    parser.add_argument("--max-sessions", type=int, default=90, choices=range(1, 91))
    args = parser.parse_args()

    store = SQLitePaperAccount(args.db)
    package = store.export_package(args.account_id, max_sessions=args.max_sessions)
    output = Path(args.output).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(
        json.dumps(package, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    temporary.replace(output)
    print(json.dumps({
        "ok": True,
        "environment": package["environment"],
        "account_id": package["account"]["account_id"],
        "sessions": len(package["sessions"]),
        "batch_id": package["batch_id"],
        "payload_sha256": package["payload_sha256"],
        "output": str(output),
        "network_upload": False,
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

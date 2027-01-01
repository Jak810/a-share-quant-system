#!/usr/bin/env python3
"""Prepare a frontend rollback in the working tree, keeping the network-first worker.

Only edits working-tree files under mobile/. Does not stage, commit, push, or deploy.
"""
import argparse
import html
import re
import subprocess
import sys
from pathlib import Path

START = "  // QIYUN-PWA-UPDATES:START"
END = "  // QIYUN-PWA-UPDATES:END"
LEGACY_REGISTRATION = '''  if("serviceWorker" in navigator && location.protocol.startsWith("http")){
    navigator.serviceWorker.register("./sw.js").then(()=>offline.textContent="已启用").catch(()=>offline.textContent="不可用");
  }else{offline.textContent="浏览器不支持";}'''


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def extract_block(text, pattern, label):
    matches = re.findall(pattern, text, flags=re.S)
    if len(matches) != 1:
        sys.exit(f"Expected exactly one {label}, found {len(matches)}")
    return matches[0]


VERSION_RE = r'  <div class="note" id="build-status">.*?</div>'
# The update script needs these elements; without them it throws and never runs.
NOTICE_RE = r'  <div class="note" id="update-notice"[^>]*>.*?</div>'
JS_RE = re.escape(START) + r".*?" + re.escape(END)


def inject(page, current, version):
    status = extract_block(current, VERSION_RE, "version marker in current page")
    updates = extract_block(current, JS_RE, "update script in current page")
    notice = extract_block(current, NOTICE_RE, "update notice in current page")
    escaped = html.escape(version, quote=True)
    status, n1 = re.subn(r'(<span id="build-version" data-build=")[^"]*("[^>]*>)[^<]*(</span>)',
                         lambda m: m.group(1) + escaped + m.group(2) + escaped + m.group(3), status)
    if n1 != 1:
        sys.exit("Could not set the rollback version marker")

    if re.search(VERSION_RE, page, flags=re.S):
        page = re.sub(VERSION_RE, lambda _: status, page, count=1, flags=re.S)
    else:
        anchor = "</header>"
        if page.count(anchor) != 1:
            sys.exit("Target page has no unique header; prepare this rollback manually")
        page = page.replace(anchor, anchor + "\n" + status.rstrip("\n"), 1)

    if re.search(NOTICE_RE, page, flags=re.S):
        page = re.sub(NOTICE_RE, lambda _: notice, page, count=1, flags=re.S)
    else:
        page = page.replace(status.rstrip("\n"), status.rstrip("\n") + "\n" + notice, 1)

    if re.search(JS_RE, page, flags=re.S):
        page = re.sub(JS_RE, lambda _: updates, page, count=1, flags=re.S)
    elif page.count(LEGACY_REGISTRATION) == 1:
        page = page.replace(LEGACY_REGISTRATION, updates, 1)
    else:
        sys.exit("Target page registration is unknown; prepare this rollback manually")
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--to", required=True, help="Git commit containing the frontend content to restore")
    parser.add_argument("--version", required=True, help="New, unique visible rollback build identifier")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", args.version):
        sys.exit("Invalid --version")

    dirty = git(root, "status", "--porcelain", "--untracked-files=all", "--", "mobile").decode()
    if dirty.strip():
        sys.exit("mobile/ has uncommitted changes; refusing to overwrite them")

    commit = git(root, "rev-parse", "--verify", args.to + "^{commit}").decode().strip()
    mobile = root / "mobile"
    current_sw = (mobile / "sw.js").read_bytes()
    if b'const CACHE = "qiyun-mobile-v' not in current_sw or b"networkFirst" not in current_sw:
        sys.exit("Current mobile/sw.js is not the network-first worker; refusing rollback")
    current_page = (mobile / "index.html").read_text(encoding="utf-8")
    current_version = extract_block(current_page, r'<span id="build-version" data-build="([^"]*)"', "current build")
    if args.version == current_version:
        sys.exit("--version must differ from the current build")

    target = {}
    listing = git(root, "ls-tree", "-r", "-z", commit, "--", "mobile/").decode().split("\0")
    for item in filter(None, listing):
        meta, name = item.split("\t", 1)
        mode = meta.split()[0]
        if mode not in ("100644", "100755"):
            sys.exit(f"Unsupported file mode for {name}: {mode}")
        if name != "mobile/sw.js":
            target[name] = (git(root, "show", f"{commit}:{name}"), mode)
    if "mobile/index.html" not in target:
        sys.exit("Target commit has no mobile/index.html")
    restored = inject(target["mobile/index.html"][0].decode("utf-8"), current_page, args.version)
    target["mobile/index.html"] = (restored.encode("utf-8"), target["mobile/index.html"][1])

    for path in sorted(mobile.rglob("*"), reverse=True):
        if path.is_symlink():
            sys.exit(f"Unexpected symlink: {path}")
    for path in sorted(mobile.rglob("*"), reverse=True):
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name != "mobile/sw.js" and name not in target:
                path.unlink()
    for name, (data, mode) in target.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o755 if mode == "100755" else 0o644)

    if (mobile / "sw.js").read_bytes() != current_sw:
        sys.exit("mobile/sw.js changed unexpectedly")
    print(f"Prepared rollback to {commit} with build {args.version}; kept current mobile/sw.js.")
    print("Review git diff. Nothing was staged, committed, pushed, or deployed.")


if __name__ == "__main__":
    main()

"""Allowlist-bound RSS/Atom metadata connector; never downloads linked article bodies."""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler
import email.utils
import xml.etree.ElementTree as ET
from typing import Callable

MAX_FEED_BYTES = 1_000_000

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch(url: str, timeout: float) -> bytes:
    req = Request(url, headers={"User-Agent": "QiyunNewsMetadata/1.55"})
    with build_opener(_NoRedirect).open(req, timeout=timeout) as response:
        if response.status != 200: raise RuntimeError(f"feed_http_{response.status}")
        data = response.read(MAX_FEED_BYTES + 1)
    if len(data) > MAX_FEED_BYTES: raise ValueError("feed exceeds size limit")
    return data

class RSSNewsConnector:
    def __init__(self, *, allowed_domains: tuple[str, ...], fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        if not allowed_domains or any(not isinstance(x, str) or not x.strip() for x in allowed_domains):
            raise ValueError("必须配置明确的来源域名白名单")
        self.allowed_domains = tuple(x.lower().strip() for x in allowed_domains)
        self.fetcher, self.timeout = fetcher, timeout

    def fetch_metadata(self, feed_url: str) -> tuple[dict, ...]:
        parsed = urlparse(feed_url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not any(host == d or host.endswith("." + d) for d in self.allowed_domains):
            raise PermissionError("RSS地址不在HTTPS域名白名单内")
        payload = self.fetcher(feed_url, self.timeout)
        if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
            raise ValueError("XML DTD/entities are not accepted")
        if len(payload) > MAX_FEED_BYTES:
            raise ValueError("feed exceeds size limit")
        root = ET.fromstring(payload)
        entries = root.findall("./channel/item")
        atom = {"a": "http://www.w3.org/2005/Atom"}
        if not entries: entries = root.findall("a:entry", atom)
        out = []
        for item in entries:
            def get(tag):
                value = item.findtext(tag)
                if value is None:
                    value = item.findtext("a:" + tag, namespaces=atom)
                if value is None and tag == "link":
                    link = item.find("a:link", atom)
                    value = link.attrib.get("href") if link is not None else None
                return value
            title, link = get("title"), get("link")
            if not title or not link or not link.startswith("https://"): continue
            published = get("pubDate") or get("published") or get("updated")
            try:
                dt = email.utils.parsedate_to_datetime(published) if published and "," in published else datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None
            except (ValueError, TypeError): dt = None
            if dt is None or dt.tzinfo is None: continue
            summary = get("description") or get("summary") or ""
            digest = sha256((title + " " + summary).encode("utf-8")).hexdigest()
            out.append({"title": title.strip(), "url": link, "published_at": dt.astimezone(timezone.utc),
                        "summary_sha256": digest, "language": "und", "raw_text_persisted": False})
        return tuple(out)

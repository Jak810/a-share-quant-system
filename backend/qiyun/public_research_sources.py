"""Paginated public-metadata adapters. No source code is downloaded or executed."""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
import xml.etree.ElementTree as ET
from typing import Callable
from .global_research import AlgorithmDiscovery

MAX_RESPONSE_BYTES = 2_000_000

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def _fetch(url: str, timeout: float) -> bytes:
    if not url.startswith("https://"):
        raise PermissionError("public discovery requires HTTPS")
    request = Request(url, headers={"User-Agent": "QiyunGlobalResearch/1.56 (metadata-only)"})
    with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"source_http_{response.status}")
        data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise ValueError("source response exceeds size limit")
    return data

def _family(text: str) -> str:
    value = text.casefold()
    rules = (
        ("reinforcement_learning", ("reinforcement learning", "policy gradient", "q-learning")),
        ("deep_learning", ("transformer", "neural network", "deep learning", "lstm")),
        ("machine_learning", ("xgboost", "random forest", "gradient boosting", "machine learning")),
        ("statistical_arbitrage", ("cointegration", "pairs trading", "statistical arbitrage")),
        ("portfolio_optimization", ("portfolio optimization", "risk parity", "black-litterman")),
        ("risk_model", ("garch", "volatility model", "expected shortfall")),
        ("momentum", ("momentum", "trend following")),
        ("mean_reversion", ("mean reversion", "reversal")),
        ("nlp_event", ("news sentiment", "event study", "natural language processing")),
    )
    for family, terms in rules:
        if any(term in value for term in terms):
            return family
    return "factor"

def _abstract_hash(value: str) -> str:
    clean = re.sub(r"\s+", " ", value or "").strip()
    return sha256(clean.encode("utf-8")).hexdigest()

def _validate(query: str, limit: int):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query无效")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit必须为1至100的整数")

class CrossrefDiscoveryConnector:
    def __init__(self, *, fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        self.fetcher, self.timeout = fetcher, timeout

    def search_page(self, query: str, *, limit: int = 20, cursor: str | None = None,
                    discovered_by: str = "crossref"):
        _validate(query, limit)
        try:
            offset = 0 if cursor is None else int(cursor)
        except (TypeError, ValueError):
            raise ValueError("Crossref cursor必须为非负整数") from None
        if offset < 0:
            raise ValueError("Crossref cursor必须为非负整数")
        url = "https://api.crossref.org/works?" + urlencode({
            "query": query, "rows": limit, "offset": offset,
            "select": "DOI,title,abstract,published,license,type",
        })
        message = json.loads(self.fetcher(url, self.timeout).decode("utf-8")).get("message", {})
        items = message.get("items", [])
        now, out = datetime.now(timezone.utc), []
        for item in items:
            doi, titles = item.get("DOI"), item.get("title") or []
            if not doi or not titles:
                continue
            abstract = re.sub(r"<[^>]+>", " ", item.get("abstract") or "")
            license_id = "UNKNOWN"
            for entry in item.get("license") or []:
                match = re.search(r"creativecommons\.org/licenses/([a-z-]+)/([0-9.]+)", entry.get("URL", ""))
                if match:
                    license_id = f"CC-{match.group(1).upper()}-{match.group(2)}"
                    break
            out.append(AlgorithmDiscovery(titles[0], _family(titles[0] + " " + abstract),
                "doi:" + doi, "PAPER", license_id, now, _abstract_hash(abstract), discovered_by))
        total = message.get("total-results")
        next_cursor = str(offset + len(items)) if len(items) == limit and (
            total is None or offset + len(items) < int(total)) else None
        return tuple(out), next_cursor

    def search(self, query: str, *, limit: int = 20, discovered_by: str = "crossref"):
        return self.search_page(query, limit=limit, discovered_by=discovered_by)[0]

class ArxivDiscoveryConnector:
    def __init__(self, *, fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        self.fetcher, self.timeout = fetcher, timeout

    def search_page(self, query: str, *, limit: int = 20, cursor: str | None = None,
                    discovered_by: str = "arxiv"):
        _validate(query, limit)
        try:
            start = 0 if cursor is None else int(cursor)
        except (TypeError, ValueError):
            raise ValueError("arXiv cursor必须为非负整数") from None
        if start < 0:
            raise ValueError("arXiv cursor必须为非负整数")
        url = "https://export.arxiv.org/api/query?" + urlencode({
            "search_query": f"all:{query}", "start": start, "max_results": limit, "sortBy": "relevance"})
        payload = self.fetcher(url, self.timeout)
        if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
            raise ValueError("XML DTD/entities are not accepted")
        root = ET.fromstring(payload)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = root.findall("a:entry", ns)
        total_text = root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
        total = int(total_text) if total_text and total_text.isdigit() else None
        now, out = datetime.now(timezone.utc), []
        for entry in entries:
            title = " ".join(entry.findtext("a:title", default="", namespaces=ns).split())
            abstract = " ".join(entry.findtext("a:summary", default="", namespaces=ns).split())
            link = next((x.attrib.get("href") for x in entry.findall("a:link", ns)
                         if x.attrib.get("rel") == "alternate"), None)
            if not title or not link or not link.startswith("https://arxiv.org/"):
                continue
            categories = tuple(x.attrib.get("term", "") for x in entry.findall("a:category", ns))
            out.append(AlgorithmDiscovery(title, _family(title + " " + abstract), link,
                "PAPER", "UNKNOWN", now, _abstract_hash(abstract), discovered_by, categories))
        next_offset = start + len(entries)
        next_cursor = str(next_offset) if len(entries) == limit and (
            total is None or next_offset < total) else None
        return tuple(out), next_cursor

    def search(self, query: str, *, limit: int = 20, discovered_by: str = "arxiv"):
        return self.search_page(query, limit=limit, discovered_by=discovered_by)[0]

class GitHubRepositoryDiscoveryConnector:
    def __init__(self, *, fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        self.fetcher, self.timeout = fetcher, timeout

    def search_page(self, query: str, *, limit: int = 20, cursor: str | None = None,
                    discovered_by: str = "github"):
        _validate(query, limit)
        try:
            page = 1 if cursor is None else int(cursor)
        except (TypeError, ValueError):
            raise ValueError("GitHub cursor必须为正整数页码") from None
        if page < 1:
            raise ValueError("GitHub cursor必须为正整数页码")
        url = "https://api.github.com/search/repositories?" + urlencode({
            "q": query, "per_page": limit, "page": page, "sort": "stars"})
        payload = json.loads(self.fetcher(url, self.timeout).decode("utf-8"))
        items = payload.get("items", [])
        now, out = datetime.now(timezone.utc), []
        for item in items:
            uri, name = item.get("html_url", ""), item.get("full_name", "")
            if not uri.startswith("https://github.com/") or not name:
                continue
            description = item.get("description") or ""
            license_id = (item.get("license") or {}).get("spdx_id") or "UNKNOWN"
            topics = tuple(item.get("topics") or ())
            out.append(AlgorithmDiscovery(name, _family(name + " " + description + " " + " ".join(topics)),
                uri, "REPOSITORY", license_id, now, _abstract_hash(description), discovered_by, topics))
        total = payload.get("total_count")
        next_cursor = str(page + 1) if len(items) == limit and (
            total is None or page * limit < int(total)) else None
        return tuple(out), next_cursor

    def search(self, query: str, *, limit: int = 20, discovered_by: str = "github"):
        return self.search_page(query, limit=limit, discovered_by=discovered_by)[0]

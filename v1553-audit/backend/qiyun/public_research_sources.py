"""Bounded public-metadata discovery adapters for Crossref, arXiv and GitHub.

Only metadata is fetched; source licenses are never inferred from a paper's
availability. Missing SPDX/license metadata is UNKNOWN and blocks automation.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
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
    request = Request(url, headers={"User-Agent": "QiyunGlobalResearch/1.55 (metadata-only)"})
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
        if any(term in value for term in terms): return family
    return "factor"


def _abstract_hash(value: str) -> str:
    clean = re.sub(r"\s+", " ", value or "").strip()
    return sha256(clean.encode("utf-8")).hexdigest()


class CrossrefDiscoveryConnector:
    def __init__(self, *, fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        self.fetcher, self.timeout = fetcher, timeout

    def search(self, query: str, *, limit: int = 20, discovered_by: str = "crossref") -> tuple[AlgorithmDiscovery, ...]:
        if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 100: raise ValueError("query/limit无效")
        url = "https://api.crossref.org/works?" + urlencode({"query": query, "rows": limit, "select": "DOI,title,abstract,published,license,type"})
        payload = json.loads(self.fetcher(url, self.timeout).decode("utf-8"))
        now = datetime.now(timezone.utc); out = []
        for item in payload.get("message", {}).get("items", []):
            doi = item.get("DOI")
            titles = item.get("title") or []
            if not doi or not titles: continue
            abstract = re.sub(r"<[^>]+>", " ", item.get("abstract") or "")
            license_id = "UNKNOWN"
            for entry in item.get("license") or []:
                url_license = entry.get("URL", "")
                match = re.search(r"creativecommons\.org/licenses/([a-z-]+)/([0-9.]+)", url_license)
                if match:
                    license_id = f"CC-{match.group(1).upper()}-{match.group(2)}"
                    break
            out.append(AlgorithmDiscovery(titles[0], _family(titles[0] + " " + abstract),
                "doi:" + doi, "PAPER", license_id, now, _abstract_hash(abstract), discovered_by))
        return tuple(out)


class ArxivDiscoveryConnector:
    def __init__(self, *, fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        self.fetcher, self.timeout = fetcher, timeout

    def search(self, query: str, *, limit: int = 20, discovered_by: str = "arxiv") -> tuple[AlgorithmDiscovery, ...]:
        if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 100: raise ValueError("query/limit无效")
        url = "https://export.arxiv.org/api/query?" + urlencode({"search_query": f"all:{query}", "start": 0, "max_results": limit, "sortBy": "relevance"})
        xml_payload = self.fetcher(url, self.timeout)
        if b"<!DOCTYPE" in xml_payload.upper() or b"<!ENTITY" in xml_payload.upper():
            raise ValueError("XML DTD/entities are not accepted")
        root = ET.fromstring(xml_payload)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        now = datetime.now(timezone.utc); out = []
        for entry in root.findall("a:entry", ns):
            title = " ".join((entry.findtext("a:title", default="", namespaces=ns)).split())
            abstract = " ".join((entry.findtext("a:summary", default="", namespaces=ns)).split())
            link = next((x.attrib.get("href") for x in entry.findall("a:link", ns) if x.attrib.get("rel") == "alternate"), None)
            if not title or not link or not link.startswith("https://arxiv.org/"): continue
            categories = tuple(x.attrib.get("term", "") for x in entry.findall("a:category", ns))
            out.append(AlgorithmDiscovery(title, _family(title + " " + abstract), link, "PAPER",
                "UNKNOWN", now, _abstract_hash(abstract), discovered_by, categories))
        return tuple(out)


class GitHubRepositoryDiscoveryConnector:
    def __init__(self, *, fetcher: Callable[[str, float], bytes] = _fetch, timeout: float = 10.0):
        self.fetcher, self.timeout = fetcher, timeout

    def search(self, query: str, *, limit: int = 20, discovered_by: str = "github") -> tuple[AlgorithmDiscovery, ...]:
        if not isinstance(query, str) or not query.strip() or not 1 <= limit <= 100: raise ValueError("query/limit无效")
        url = "https://api.github.com/search/repositories?" + urlencode({"q": query, "per_page": limit, "sort": "stars"})
        payload = json.loads(self.fetcher(url, self.timeout).decode("utf-8"))
        now = datetime.now(timezone.utc); out = []
        for item in payload.get("items", []):
            uri = item.get("html_url", "")
            name = item.get("full_name", "")
            if not uri.startswith("https://github.com/") or not name: continue
            description = item.get("description") or ""
            license_id = (item.get("license") or {}).get("spdx_id") or "UNKNOWN"
            topics = tuple(item.get("topics") or ())
            out.append(AlgorithmDiscovery(name, _family(name + " " + description + " " + " ".join(topics)),
                uri, "REPOSITORY", license_id, now, _abstract_hash(description), discovered_by, topics))
        return tuple(out)

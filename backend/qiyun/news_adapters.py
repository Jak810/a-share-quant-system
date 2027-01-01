"""Licensed-aware global news source adapters.

Paid or unlicensed wires fail closed. Public metadata adapters may use the
existing allowlisted RSS connector. This module never scrapes paywalled pages
and never treats a missing feed as an empty successful collection.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .rss_news_connector import RSSNewsConnector


STATUS_AVAILABLE_METADATA = "available_metadata_only"
STATUS_BLOCKED_ON_DATA = "blocked_on_data"
STATUS_BLOCKED_LICENSE = "blocked_license"


@dataclass(frozen=True)
class NewsAdapterStatus:
    adapter_id: str
    category: str
    availability: str
    license_policy: str
    notes: str


ADAPTERS: tuple[NewsAdapterStatus, ...] = (
    NewsAdapterStatus("reuters", "international_financial", STATUS_BLOCKED_LICENSE, "paid-wire",
                      "Reuters content requires a paid license; adapter refuses collection."),
    NewsAdapterStatus("bloomberg", "international_financial", STATUS_BLOCKED_LICENSE, "paid-wire",
                      "Bloomberg content requires a paid license; adapter refuses collection."),
    NewsAdapterStatus("financial_times", "international_financial", STATUS_BLOCKED_LICENSE, "paid-wire",
                      "Financial Times is paywalled; adapter refuses collection."),
    NewsAdapterStatus("cnbc", "international_financial", STATUS_BLOCKED_LICENSE, "restricted-media",
                      "CNBC redistribution is not licensed in this repository."),
    NewsAdapterStatus("official_government", "macro_policy", STATUS_AVAILABLE_METADATA, "public-notice-metadata",
                      "Official public notices may be collected as metadata when an allowlisted feed is configured."),
    NewsAdapterStatus("sse_announcements", "exchange", STATUS_BLOCKED_ON_DATA, "exchange-public-notice",
                      "SSE announcement feed is not configured; no scrape fallback."),
    NewsAdapterStatus("szse_announcements", "exchange", STATUS_BLOCKED_ON_DATA, "exchange-public-notice",
                      "SZSE announcement feed is not configured; no scrape fallback."),
    NewsAdapterStatus("bse_announcements", "exchange", STATUS_BLOCKED_ON_DATA, "exchange-public-notice",
                      "BSE announcement feed is not configured; no scrape fallback."),
    NewsAdapterStatus("allowlisted_rss", "reputable_provider", STATUS_AVAILABLE_METADATA, "metadata-only",
                      "Allowlisted HTTPS RSS/Atom metadata only; article bodies are not downloaded."),
)


def adapter_status(adapter_id: str) -> NewsAdapterStatus:
    for item in ADAPTERS:
        if item.adapter_id == adapter_id:
            return item
    raise ValueError(f"未知新闻适配器{adapter_id}")


def collect_from_adapter(
    adapter_id: str,
    *,
    feed_url: str | None = None,
    allowed_domains: tuple[str, ...] = (),
    fetcher: Callable[[str, float], bytes] | None = None,
) -> tuple[dict, ...]:
    status = adapter_status(adapter_id)
    if status.availability != STATUS_AVAILABLE_METADATA:
        raise PermissionError(
            f"{adapter_id}当前不可用:{status.availability}; {status.notes}"
        )
    if not feed_url:
        raise ValueError(f"{adapter_id}缺少已配置的公开元数据feed，禁止假装采集成功")
    connector = RSSNewsConnector(
        allowed_domains=allowed_domains or tuple(),
        fetcher=fetcher,
    ) if fetcher is not None else RSSNewsConnector(allowed_domains=allowed_domains)
    if not allowed_domains:
        raise ValueError("公开元数据采集必须提供域名白名单")
    return connector.fetch_metadata(feed_url)

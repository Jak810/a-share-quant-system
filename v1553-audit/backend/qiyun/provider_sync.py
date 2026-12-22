"""Ordered provider failover for research-grade historical market-data sync.

Only transport/provider fetch failures trigger fallback. Returned data that fails
contract validation, or conflicts with the local store, is never silently replaced.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .data_ingest import OHLCVBar
from .market_store import BarRequest, MarketDataProvider, SQLiteMarketStore, SyncReport, sync_provider


@dataclass(frozen=True)
class ProviderAttempt:
    provider: str
    status: str
    detail: str


@dataclass(frozen=True)
class FailoverSyncReport:
    sync: SyncReport
    attempts: tuple[ProviderAttempt, ...]
    used_fallback: bool


class _FetchedProvider:
    """Adapter that lets the existing strict sync path validate fetched bars."""
    def __init__(self, provider_id: str, bars: Sequence[OHLCVBar]):
        self.provider_id = provider_id
        self._bars = tuple(bars)

    def fetch_bars(self, request: BarRequest) -> Sequence[OHLCVBar]:
        return self._bars


def sync_with_failover(providers: Sequence[MarketDataProvider], request: BarRequest,
                       store: SQLiteMarketStore) -> FailoverSyncReport:
    """Try providers in caller-defined priority order.

    Fallback occurs only if fetching raises or returns no rows. Once a provider
    returns rows, all schema/range/source/storage checks are fail-closed and an
    error is propagated rather than trying another vendor and hiding the issue.
    """
    if not providers:
        raise ValueError("至少需要配置一个行情供应商")
    ids = [p.provider_id for p in providers]
    if any(not isinstance(pid, str) or not pid.strip() for pid in ids):
        raise ValueError("供应商标识不能为空")
    if len(set(ids)) != len(ids):
        raise ValueError("备用供应商标识不能重复")

    attempts: list[ProviderAttempt] = []
    for index, provider in enumerate(providers):
        try:
            bars = tuple(provider.fetch_bars(request))
        except Exception as exc:
            attempts.append(ProviderAttempt(provider.provider_id, "fetch_failed",
                                            f"{type(exc).__name__}: {exc}"))
            continue
        if not bars:
            attempts.append(ProviderAttempt(provider.provider_id, "empty", "供应商返回空数据"))
            continue

        # Contract or persistence errors deliberately escape: do not mask bad data.
        report = sync_provider(_FetchedProvider(provider.provider_id, bars), request, store)
        attempts.append(ProviderAttempt(provider.provider_id, "success", "行情已通过合同校验并写入本地库"))
        return FailoverSyncReport(report, tuple(attempts), index > 0)

    detail = "; ".join(f"{a.provider}: {a.detail}" for a in attempts)
    raise RuntimeError(f"所有行情供应商均获取失败，未写入数据。{detail}")

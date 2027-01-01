"""Licensed market-data vendor adapters.

Wind, Choice, iFinD and other paid terminals are not licensed in this
repository. Every call fails closed. There is no scrape or public-web fallback.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .market_store import BarRequest


STATUS_BLOCKED_LICENSE = "blocked_license"

LICENSED_VENDORS = ("wind", "choice", "ifind", "csindex_licensed_feed")


@dataclass(frozen=True)
class LicensedVendorStatus:
    vendor_id: str
    availability: str
    notes: str


def licensed_vendor_status(vendor_id: str) -> LicensedVendorStatus:
    if vendor_id not in LICENSED_VENDORS:
        raise ValueError(f"未知持牌行情供应商:{vendor_id}")
    return LicensedVendorStatus(
        vendor_id,
        STATUS_BLOCKED_LICENSE,
        "持牌行情终端未授权；适配器拒绝采集，禁止改用未授权抓取。",
    )


class LicensedMarketVendor:
    """Fail-closed adapter for a named licensed vendor."""

    def __init__(self, vendor_id: str):
        self.status = licensed_vendor_status(vendor_id)
        self.provider_id = f"licensed_{vendor_id}"

    def fetch_bars(self, request: BarRequest):
        raise PermissionError(
            f"{self.status.vendor_id}当前不可用:{self.status.availability}; {self.status.notes}"
        )

    def fetch_calendar(self, exchange: str, start: date, end: date):
        raise PermissionError(
            f"{self.status.vendor_id}交易日历不可用:{self.status.availability}"
        )

    def fetch_security_master(self):
        raise PermissionError(
            f"{self.status.vendor_id}证券主数据不可用:{self.status.availability}"
        )

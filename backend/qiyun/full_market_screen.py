"""Candidate-grade full-market eligibility screen for SH/SZ/BJ stocks and ETFs.

The screen consumes caller-supplied data but refuses to produce a result until
the complete security-master snapshot is cryptographically verified.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Mapping, Sequence
from .candidate_grade_universe import scan_candidate_grade_universe
from .data_ingest import DataBatch
from .dataset_provenance import SignedDatasetManifest
from .market_rules import resolve_instrument_rule
from .universe import ScanConfig, SecurityAttributePeriod, SecurityMasterRecord, UniverseScanReport

REQUIRED_EXCHANGES = ("SSE", "SZSE", "BSE")

@dataclass(frozen=True)
class FullMarketScreenConfig:
    universe: ScanConfig = ScanConfig(
        include_etf=True, exclude_st=True, min_listing_calendar_days=60,
        allowed_boards=("MAIN", "STAR", "CHINEXT", "BSE", "ETF"),
        require_board_rules=True, min_average_amount=20_000_000.0,
    )
    require_all_exchanges: bool = True
    require_etf_coverage: bool = True
    min_master_names: int = 1

@dataclass(frozen=True)
class FullMarketScreenReport:
    status: str
    as_of: date
    exchanges_present: tuple[str, ...]
    stock_count: int
    etf_count: int
    universe: UniverseScanReport
    board_rules: tuple[str, ...]
    warnings: tuple[str, ...]
    security_master_provider_id: str
    security_master_snapshot_sha256: str
    security_master_manifest_sha256: str
    live_permission: bool = False

def screen_full_market(
    batch: DataBatch,
    security_master: Sequence[SecurityMasterRecord],
    *,
    historical_attributes: Sequence[SecurityAttributePeriod],
    calendar_open: bool,
    as_of: datetime,
    security_master_manifest: SignedDatasetManifest,
    security_master_verifier: Callable[[str, bytes, str], bool],
    trusted_security_master_providers: frozenset[str],
    security_master_dataset_id: str,
    etf_settlement: Mapping[str, int] | None = None,
    etf_limit_pct: Mapping[str, float] | None = None,
    config: FullMarketScreenConfig = FullMarketScreenConfig(),
) -> FullMarketScreenReport:
    if type(calendar_open) is not bool:
        raise ValueError("交易日开市状态必须为bool，禁止猜测")
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("筛选时点必须带时区")
    if not historical_attributes:
        raise ValueError("全市场筛选必须提供点时证券属性，禁止使用静态主数据冒充历史状态")
    if not calendar_open:
        raise ValueError("非交易日不得生成全市场可交易名单")

    verified = scan_candidate_grade_universe(
        batch, security_master, historical_attributes,
        manifest=security_master_manifest, verifier=security_master_verifier,
        allowed_providers=trusted_security_master_providers,
        expected_dataset_id=security_master_dataset_id,
        config=config.universe, as_of=as_of,
    )
    day = as_of.date()
    master = {item.code: item for item in security_master}
    attr_by_code = {}
    for item in historical_attributes:
        if item.effective_from <= day and (item.effective_to is None or day < item.effective_to):
            if item.code in attr_by_code:
                raise ValueError(f"历史属性查询出现重叠记录: {item.code}")
            attr_by_code[item.code] = item
    # Every master row participates in the full-market denominator and must
    # have an effective-dated classification at the requested session.
    for code in master:
        if code not in attr_by_code:
            raise PermissionError(f"全市场主数据缺少该时点属性: {code}")

    exchanges = tuple(sorted({item.exchange for item in security_master}))
    stocks = tuple(item for item in security_master if not attr_by_code[item.code].is_etf)
    etfs = tuple(item for item in security_master if attr_by_code[item.code].is_etf)
    warnings = []
    missing = [name for name in REQUIRED_EXCHANGES if name not in exchanges]
    if config.require_all_exchanges and missing:
        warnings.append("缺少交易所主数据:" + ",".join(missing))
    if config.require_etf_coverage and not etfs:
        warnings.append("证券主数据未包含ETF")
    if len(security_master) < config.min_master_names:
        warnings.append("证券主数据数量不足")

    rules = []
    settlement, limits = dict(etf_settlement or {}), dict(etf_limit_pct or {})
    for candidate in verified.report.candidates:
        attributes = attr_by_code[candidate.code]
        is_etf, is_st, board = attributes.is_etf, attributes.is_st, attributes.board
        t_plus = settlement.get(candidate.code) if is_etf else None
        if is_etf and t_plus not in {0, 1}:
            warnings.append(f"{candidate.code}缺少显式ETF结算周期")
            continue
        limit = limits.get(candidate.code) if is_etf else None
        if is_etf and limit is None:
            warnings.append(f"{candidate.code}缺少显式ETF涨跌幅")
            continue
        rule = resolve_instrument_rule(
            code=candidate.code, board=board, is_etf=is_etf, is_st=is_st,
            as_of=day, source="full_market_screen",
            explicit_t_plus=t_plus, explicit_limit_pct=limit,
        )
        rules.append(f"{rule.code}:{rule.board}:lot={rule.lot_size}:t+{rule.t_plus}:limit={rule.limit_pct}")

    blocked = bool(missing) or (config.require_etf_coverage and not etfs) or any(
        "缺少显式ETF结算周期" in item or "缺少显式ETF涨跌幅" in item for item in warnings
    )
    status = "BLOCKED_INCOMPLETE_UNIVERSE" if blocked else "RESEARCH_ONLY"
    return FullMarketScreenReport(
        status, day, exchanges, len(stocks), len(etfs), verified.report, tuple(rules),
        tuple(warnings), verified.provider_id, verified.snapshot_sha256,
        verified.manifest_sha256, False,
    )

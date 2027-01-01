"""Candidate-grade point-in-time universe gate with signed snapshot binding."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import Callable, Sequence
from .data_ingest import DataBatch
from .dataset_provenance import SignedDatasetManifest
from .universe import ScanConfig, SecurityAttributePeriod, SecurityMasterRecord, UniverseScanReport, scan_universe

def security_master_snapshot_sha256(security_master: Sequence[SecurityMasterRecord],
                                    historical_attributes: Sequence[SecurityAttributePeriod]) -> str:
    if any(not isinstance(x, SecurityMasterRecord) for x in security_master):
        raise TypeError("security_master must contain SecurityMasterRecord")
    if any(not isinstance(x, SecurityAttributePeriod) for x in historical_attributes):
        raise TypeError("historical_attributes must contain SecurityAttributePeriod")
    master_rows = [{
        "code": x.code, "name": x.name, "exchange": x.exchange, "board": x.board,
        "industry": x.industry, "listed_on": x.listed_on.isoformat(),
        "delisted_on": x.delisted_on.isoformat() if x.delisted_on else None,
        "is_st": x.is_st, "is_etf": x.is_etf, "active": x.active,
    } for x in sorted(security_master, key=lambda v: v.code)]
    attribute_rows = [{
        "code": x.code, "effective_from": x.effective_from.isoformat(),
        "effective_to": x.effective_to.isoformat() if x.effective_to else None,
        "board": x.board, "industry": x.industry, "is_st": x.is_st,
        "is_etf": x.is_etf, "source": x.source, "source_sha256": x.source_sha256,
    } for x in sorted(historical_attributes, key=lambda v: (v.code, v.effective_from, v.source))]
    payload = {"schema": "qiyun-security-master-snapshot-v1",
               "security_master": master_rows, "historical_attributes": attribute_rows}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"), allow_nan=False).encode("utf-8")
    return sha256(raw).hexdigest()

@dataclass(frozen=True)
class CandidateGradeUniverseResult:
    report: UniverseScanReport
    provider_id: str
    snapshot_id: str
    snapshot_sha256: str
    manifest_sha256: str
    status: str = "VERIFIED_INPUT_PROVENANCE"

def scan_candidate_grade_universe(
    batch: DataBatch, security_master: Sequence[SecurityMasterRecord],
    historical_attributes: Sequence[SecurityAttributePeriod], *,
    manifest: SignedDatasetManifest, verifier: Callable[[str, bytes, str], bool],
    allowed_providers: frozenset[str], expected_dataset_id: str,
    config: ScanConfig = ScanConfig(), as_of: datetime | None = None,
) -> CandidateGradeUniverseResult:
    if not isinstance(batch, DataBatch) or not batch.bars:
        raise ValueError("candidate-grade scan requires a non-empty DataBatch")
    if not isinstance(manifest, SignedDatasetManifest):
        raise TypeError("candidate-grade scan requires SignedDatasetManifest")
    if not isinstance(expected_dataset_id, str) or not expected_dataset_id.strip():
        raise ValueError("expected_dataset_id must be explicit")
    cutoff = as_of or max(bar.timestamp for bar in batch.bars)
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("candidate-grade as_of must be timezone-aware")
    if manifest.dataset_id != expected_dataset_id:
        raise PermissionError("security-master manifest dataset_id mismatch")
    master, attributes = tuple(security_master), tuple(historical_attributes)
    snapshot_hash = security_master_snapshot_sha256(master, attributes)
    if not manifest.verify(verifier, expected_dataset_sha256=snapshot_hash,
                           as_of=cutoff, allowed_providers=allowed_providers):
        raise PermissionError("candidate-grade security-master signature/provider/hash/time verification failed")
    master_by_code = {x.code: x for x in master}
    if len(master_by_code) != len(master):
        raise ValueError("duplicate security-master code")
    attributes_by_code: dict[str, list[SecurityAttributePeriod]] = {}
    for item in attributes:
        attributes_by_code.setdefault(item.code, []).append(item)
    for code, rows in attributes_by_code.items():
        rows.sort(key=lambda x: x.effective_from)
        for previous, current in zip(rows, rows[1:]):
            if previous.effective_to is None or previous.effective_to > current.effective_from:
                raise ValueError(f"overlapping point-in-time attributes: {code}")
    codes = {bar.code for bar in batch.bars if bar.timestamp <= cutoff}
    for code in codes:
        if code not in master_by_code:
            raise PermissionError(f"candidate-grade security master missing: {code}")
        latest_day = max(bar.timestamp.date() for bar in batch.bars
                         if bar.code == code and bar.timestamp <= cutoff)
        matches = [x for x in attributes_by_code.get(code, ())
                   if x.effective_from <= latest_day and
                   (x.effective_to is None or latest_day < x.effective_to)]
        if len(matches) != 1:
            raise PermissionError(f"candidate-grade point-in-time attributes missing/ambiguous: {code}")
    report = scan_universe(batch, master, config=config, as_of=cutoff,
        historical_attributes=attributes, require_point_in_time_attributes=True)
    return CandidateGradeUniverseResult(report, manifest.provider_id, manifest.snapshot_id,
        snapshot_hash, manifest.manifest_sha256)

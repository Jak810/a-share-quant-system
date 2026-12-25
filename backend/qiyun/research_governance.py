"""Research candidate quality gates, multiple-testing correction and dual human admission.

This module is research governance only. Admission never grants order, broker or
production execution authority. Statistical ranking is a screening tool, not a
profitability guarantee.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from numbers import Real
from pathlib import Path
import sqlite3
from typing import Callable, Sequence

from .data_quality import DatasetQualityEvidence
from .dataset_provenance import SignedDatasetManifest
from .experiment_registry import AppendOnlyExperimentRegistry
from .research_experiment_pipeline import ResearchExperimentRecorder


def _positive_timeout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("timeout必须为有限正数")
    try:
        result = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError("timeout必须为有限正数") from None
    if not math.isfinite(result) or result <= 0:
        raise ValueError("timeout必须为有限正数")
    return result


def _canonical_identifier(value: object, name: str, *, limit: int = 256) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name}必须为规范化的非空字符串")
    return value


def _digest(value: object, name: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{name}必须为64位小写SHA-256")
    return value


def _probability(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name}必须为[0,1]有限实数")
    try:
        result = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{name}必须为[0,1]有限实数") from None
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError(f"{name}必须为[0,1]有限实数")
    return result


def benjamini_hochberg(p_values: Sequence[Real]) -> tuple[float, ...]:
    """Return Benjamini-Hochberg adjusted p-values in original input order."""
    if not isinstance(p_values, Sequence) or isinstance(p_values, (str, bytes)) or not p_values:
        raise ValueError("p_values必须为非空序列")
    values = [_probability(value, "p_value") for value in p_values]
    count = len(values)
    ordered = sorted(enumerate(values), key=lambda pair: (pair[1], pair[0]))
    adjusted = [1.0] * count
    running = 1.0
    for rank in range(count, 0, -1):
        index, value = ordered[rank - 1]
        running = min(running, value * count / rank)
        adjusted[index] = min(1.0, running)
    return tuple(adjusted)


@dataclass(frozen=True)
class ResearchCandidate:
    candidate_id: str
    version: str
    artifact_sha256: str
    evidence_sha256: str
    p_value: float
    oos_sharpe: float
    max_drawdown: float
    observations: int
    pbo: float
    point_in_time: bool
    survivorship_free: bool
    includes_delisted: bool
    nested_walk_forward_passed: bool
    embargo_passed: bool
    cost_stress_passed: bool
    dataset_quality: DatasetQualityEvidence | None = None
    dataset_provenance: SignedDatasetManifest | None = None

    def __post_init__(self) -> None:
        for name in ("candidate_id", "version"):
            _canonical_identifier(getattr(self, name), name, limit=128)
        _digest(self.artifact_sha256, "artifact_sha256")
        _digest(self.evidence_sha256, "evidence_sha256")
        _probability(self.p_value, "p_value")
        _probability(self.pbo, "pbo")
        for name in ("oos_sharpe", "max_drawdown"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, Real):
                raise ValueError(f"{name}必须为有限实数")
            try:
                number = float(value)
            except (OverflowError, TypeError, ValueError):
                raise ValueError(f"{name}必须为有限实数") from None
            if not math.isfinite(number):
                raise ValueError(f"{name}必须为有限实数")
        if self.max_drawdown < 0 or self.max_drawdown > 1:
            raise ValueError("max_drawdown必须在[0,1]")
        if isinstance(self.observations, bool) or not isinstance(self.observations, int) or self.observations < 1:
            raise ValueError("observations必须为正整数")
        for name in ("point_in_time", "survivorship_free", "includes_delisted",
                     "nested_walk_forward_passed", "embargo_passed", "cost_stress_passed"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name}必须为bool")
        if self.dataset_quality is not None and not isinstance(self.dataset_quality, DatasetQualityEvidence):
            raise ValueError("dataset_quality必须为DatasetQualityEvidence")
        if self.dataset_provenance is not None and not isinstance(self.dataset_provenance, SignedDatasetManifest):
            raise ValueError("dataset_provenance必须为SignedDatasetManifest")


@dataclass(frozen=True)
class RankedCandidate:
    candidate_id: str
    adjusted_p_value: float
    pbo: float
    oos_sharpe: float
    eligible: bool
    blockers: tuple[str, ...]
    rank: int | None
    executable: bool = False



@dataclass(frozen=True)
class RunnerQuiescenceAttestation:
    """Independently signed barrier proving a runner family is quiescent.

    The proof binds the sealed inventory digest/count and a registered runner
    inventory digest. A zero active-run count is mandatory; a timeout is not
    a quiescence proof.
    """
    family_id: str
    inventory_sha256: str
    experiment_count: int
    runner_inventory_sha256: str
    barrier_id: str
    active_run_count: int
    signer_id: str
    issued_at: datetime
    expires_at: datetime
    signature: str

    def __post_init__(self) -> None:
        for name in ("family_id", "barrier_id", "signer_id", "signature"):
            _canonical_identifier(getattr(self, name), name, limit=8192)
        _digest(self.inventory_sha256, "inventory_sha256")
        _digest(self.runner_inventory_sha256, "runner_inventory_sha256")
        if (isinstance(self.experiment_count, bool) or not isinstance(self.experiment_count, int)
                or self.experiment_count < 1):
            raise ValueError("experiment_count必须为正整数")
        if isinstance(self.active_run_count, bool) or not isinstance(self.active_run_count, int) or self.active_run_count < 0:
            raise ValueError("active_run_count必须为非负整数")
        if self.active_run_count != 0:
            raise ValueError("runner quiescence proof必须证明active_run_count为0")
        for name in ("issued_at", "expires_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name}必须为带时区时间")
        issued = self.issued_at.astimezone(timezone.utc)
        expires = self.expires_at.astimezone(timezone.utc)
        if expires <= issued:
            raise ValueError("runner quiescence proof有效期无效")
        if expires - issued > timedelta(minutes=15):
            raise ValueError("runner quiescence proof有效期不得超过15分钟")

    def canonical_payload(self) -> bytes:
        payload = {
            "family_id": self.family_id,
            "inventory_sha256": self.inventory_sha256,
            "experiment_count": self.experiment_count,
            "runner_inventory_sha256": self.runner_inventory_sha256,
            "barrier_id": self.barrier_id,
            "active_run_count": self.active_run_count,
            "signer_id": self.signer_id,
            "issued_at": self.issued_at.astimezone(timezone.utc).isoformat(),
            "expires_at": self.expires_at.astimezone(timezone.utc).isoformat(),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")


def verify_runner_quiescence_attestation(
    attestation: RunnerQuiescenceAttestation, *, family_id: str,
    inventory_sha256: str, experiment_count: int,
    verifier: Callable[..., bool], now: datetime,
) -> str:
    """Verify an external runner-controller barrier for this exact sealed family."""
    if not isinstance(attestation, RunnerQuiescenceAttestation) or not callable(verifier):
        raise PermissionError("必须提供外部runner quiescence证明和独立验证器")
    if (attestation.family_id != family_id
            or attestation.inventory_sha256 != inventory_sha256
            or attestation.experiment_count != experiment_count):
        raise PermissionError("runner quiescence证明与封存实验族库存不匹配")
    if attestation.active_run_count != 0:
        raise PermissionError("runner仍有活动实验，禁止签发实验族证明")
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now必须为带时区时间")
    instant = now.astimezone(timezone.utc)
    if (attestation.issued_at.astimezone(timezone.utc) > instant
            or attestation.expires_at.astimezone(timezone.utc) <= instant):
        raise PermissionError("runner quiescence证明尚未生效或已过期")
    try:
        accepted = verifier(
            signer_id=attestation.signer_id,
            canonical_payload=attestation.canonical_payload(),
            signature=attestation.signature,
        )
    except Exception as exc:
        raise PermissionError("runner quiescence签名验证异常") from exc
    if accepted is not True:
        raise PermissionError("runner quiescence签名或控制器身份验证失败")
    material = attestation.canonical_payload() + b"." + attestation.signature.encode("utf-8")
    return sha256(material).hexdigest()


@dataclass(frozen=True)
class ExperimentFamilyAttestation:
    """Externally signed claim about a complete, immutable experiment inventory.

    inventory_sha256 covers every experiment in the predeclared family,
    including failed, abandoned and excluded runs. runner_barrier_sha256 binds
    a separately signed zero-active-run proof from the runner controller. The
    injected verifier authenticates the family signer over canonical_payload().
    """
    family_id: str
    inventory_sha256: str
    experiment_count: int
    candidate_set_sha256: str
    runner_barrier_sha256: str
    signer_id: str
    issued_at: datetime
    expires_at: datetime
    signature: str

    def __post_init__(self) -> None:
        for name in ("family_id", "signer_id", "signature"):
            _canonical_identifier(getattr(self, name), name, limit=8192)
        _digest(self.inventory_sha256, "inventory_sha256")
        _digest(self.candidate_set_sha256, "candidate_set_sha256")
        _digest(self.runner_barrier_sha256, "runner_barrier_sha256")
        if (isinstance(self.experiment_count, bool) or not isinstance(self.experiment_count, int)
                or self.experiment_count < 1):
            raise ValueError("experiment_count必须为正整数")
        for name in ("issued_at", "expires_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name}必须为带时区时间")
        issued = self.issued_at.astimezone(timezone.utc)
        expires = self.expires_at.astimezone(timezone.utc)
        if expires <= issued:
            raise ValueError("attestation有效期无效")
        if expires - issued > timedelta(minutes=15):
            raise ValueError("实验族完整性证明有效期不得超过15分钟")

    def canonical_payload(self) -> bytes:
        payload = {
            "family_id": self.family_id,
            "inventory_sha256": self.inventory_sha256,
            "experiment_count": self.experiment_count,
            "candidate_set_sha256": self.candidate_set_sha256,
            "runner_barrier_sha256": self.runner_barrier_sha256,
            "signer_id": self.signer_id,
            "issued_at": self.issued_at.astimezone(timezone.utc).isoformat(),
            "expires_at": self.expires_at.astimezone(timezone.utc).isoformat(),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")


def candidate_family_digest(candidates: Sequence[ResearchCandidate]) -> str:
    """Hash the exact candidate revisions and raw p-values covered by family FDR."""
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)) or not candidates:
        raise ValueError("candidates必须为非空序列")
    if any(not isinstance(item, ResearchCandidate) for item in candidates):
        raise ValueError("候选项类型无效")
    # Bind the complete immutable candidate record, not just the raw p-value:
    # eligibility metrics and quality flags must not be swappable after signing.
    rows = []
    for item in sorted(candidates, key=lambda row: row.candidate_id):
        row = asdict(item)
        manifest = item.dataset_provenance
        row["dataset_provenance"] = None if manifest is None else {
            "signed_payload": manifest.signed_payload().decode("utf-8"),
            "signature": manifest.signature,
        }
        rows.append(row)
    return sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def verify_experiment_family_attestation(
    candidates: Sequence[ResearchCandidate], attestation: ExperimentFamilyAttestation,
    *, verifier: Callable[..., bool], now: datetime,
) -> str:
    """Verify signed inventory completeness and exact candidate/p-value binding."""
    if not isinstance(attestation, ExperimentFamilyAttestation) or not callable(verifier):
        raise PermissionError("必须提供有效的实验族完整性证明和独立验证器")
    instant = (now.astimezone(timezone.utc)
               if isinstance(now, datetime) and now.tzinfo is not None
               and now.utcoffset() is not None else None)
    if instant is None:
        raise ValueError("now必须为带时区时间")
    issued = attestation.issued_at.astimezone(timezone.utc)
    expires = attestation.expires_at.astimezone(timezone.utc)
    if issued > instant or expires <= instant:
        raise PermissionError("实验族完整性证明尚未生效或已过期")
    if attestation.experiment_count < len(candidates):
        raise PermissionError("实验清单数量少于候选数量")
    if attestation.candidate_set_sha256 != candidate_family_digest(candidates):
        raise PermissionError("实验族证明与当前候选版本或p值集合不匹配")
    try:
        accepted = verifier(signer_id=attestation.signer_id,
                            canonical_payload=attestation.canonical_payload(),
                            signature=attestation.signature)
    except Exception as exc:
        raise PermissionError("实验族签名验证异常") from exc
    if accepted is not True:
        raise PermissionError("实验族签名或签发者身份验证失败")
    return attestation.inventory_sha256



def attest_sealed_experiment_family(
    registry: AppendOnlyExperimentRegistry, family_id: str,
    candidates: Sequence[ResearchCandidate], *, recorder: ResearchExperimentRecorder,
    runner_barrier: RunnerQuiescenceAttestation,
    runner_barrier_verifier: Callable[..., bool], now: datetime,
    signer_id: str, signer: Callable[..., str], issued_at: datetime,
    expires_at: datetime,
) -> ExperimentFamilyAttestation:
    """Sign only after parity and an independently signed zero-active-run barrier.

    The runner-controller proof must bind this exact sealed inventory digest and
    count. The parity check remains point-in-time across two SQLite stores; this
    barrier does not independently prove that an upstream runner reported every
    trial, and its runner inventory must be governed by the external controller.
    """
    if (not isinstance(registry, AppendOnlyExperimentRegistry)
            or not isinstance(recorder, ResearchExperimentRecorder)
            or recorder.inventory_registry is not registry
            or not callable(signer)):
        raise ValueError("必须提供同一实验登记库对应的ResearchExperimentRecorder和独立签名器")
    sealed = registry.get_sealed(family_id)
    parity_count = recorder.verify_family_inventory_parity(family_id)
    if parity_count != sealed.experiment_count:
        raise PermissionError("封存库存数量与已完成算法实验数量不一致")
    if sealed.experiment_count < len(candidates):
        raise PermissionError("封存实验清单数量少于候选集合")
    runner_barrier_digest = verify_runner_quiescence_attestation(
        runner_barrier, family_id=sealed.family_id,
        inventory_sha256=sealed.inventory_sha256,
        experiment_count=sealed.experiment_count,
        verifier=runner_barrier_verifier, now=now,
    )
    draft = ExperimentFamilyAttestation(
        family_id=sealed.family_id,
        inventory_sha256=sealed.inventory_sha256,
        experiment_count=sealed.experiment_count,
        candidate_set_sha256=candidate_family_digest(candidates),
        runner_barrier_sha256=runner_barrier_digest,
        signer_id=signer_id,
        issued_at=issued_at,
        expires_at=expires_at,
        signature="pending-signature",
    )
    try:
        signature = signer(
            signer_id=signer_id,
            canonical_payload=draft.canonical_payload(),
        )
    except Exception as exc:
        raise PermissionError("实验族签名生成失败") from exc
    if not isinstance(signature, str) or not signature or signature != signature.strip():
        raise PermissionError("签名器未返回规范化签名")
    return replace(draft, signature=signature)

def _verified_dataset_bindings(
    candidates: Sequence[ResearchCandidate], *, verifier: Callable[[str, bytes, str], bool] | None,
    allowed_providers: frozenset[str] | None, as_of: datetime,
) -> frozenset[tuple[str, str, str, str]]:
    """Return candidate-specific bindings backed by trusted, point-in-time signatures."""
    if verifier is None or not callable(verifier) or not isinstance(allowed_providers, frozenset) or not allowed_providers:
        return frozenset()
    verified = set()
    for candidate in candidates:
        quality = candidate.dataset_quality
        manifest = candidate.dataset_provenance
        if quality is None or manifest is None or manifest.dataset_sha256 != quality.dataset_sha256:
            continue
        if manifest.verify(
            verifier, expected_dataset_sha256=quality.dataset_sha256,
            as_of=as_of, allowed_providers=allowed_providers,
        ):
            verified.add((candidate.candidate_id, candidate.version, candidate.artifact_sha256, manifest.manifest_sha256))
    return frozenset(verified)

def _rank_candidates_core(
    candidates: Sequence[ResearchCandidate], *,
    false_discovery_rate: float = 0.05,
    max_pbo: float = 0.20,
    max_drawdown: float = 0.35,
    min_observations: int = 100,
    verified_dataset_bindings: frozenset[tuple[str, str, str, str]] = frozenset(),
) -> tuple[RankedCandidate, ...]:
    """Internal ranking primitive; callers must pass the signed public gate first."""
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)) or not candidates:
        raise ValueError("candidates必须为非空序列")
    if any(not isinstance(item, ResearchCandidate) for item in candidates):
        raise ValueError("候选项类型无效")
    ids = [item.candidate_id for item in candidates]
    if len(set(ids)) != len(ids):
        raise ValueError("候选策略ID不得重复")
    fdr = _probability(false_discovery_rate, "false_discovery_rate")
    pbo_limit = _probability(max_pbo, "max_pbo")
    dd_limit = _probability(max_drawdown, "max_drawdown")
    if isinstance(min_observations, bool) or not isinstance(min_observations, int) or min_observations < 1:
        raise ValueError("min_observations必须为正整数")

    q_values = benjamini_hochberg([item.p_value for item in candidates])
    assessed = []
    for item, q_value in zip(candidates, q_values):
        blockers = []
        if q_value > fdr: blockers.append("MULTIPLE_TESTING_FDR")
        if item.pbo > pbo_limit: blockers.append("PBO_TOO_HIGH")
        if item.oos_sharpe <= 0: blockers.append("NON_POSITIVE_OOS_SHARPE")
        if item.max_drawdown > dd_limit: blockers.append("DRAWDOWN_LIMIT")
        if item.observations < min_observations: blockers.append("INSUFFICIENT_OBSERVATIONS")
        if not item.point_in_time: blockers.append("POINT_IN_TIME_UNVERIFIED")
        if not item.survivorship_free or not item.includes_delisted: blockers.append("SURVIVORSHIP_BIAS_UNCONTROLLED")
        if not item.nested_walk_forward_passed: blockers.append("NESTED_WALK_FORWARD_FAILED")
        if not item.embargo_passed: blockers.append("LABEL_OVERLAP_OR_EMBARGO_FAILED")
        if not item.cost_stress_passed: blockers.append("COST_STRESS_FAILED")
        if item.dataset_quality is None:
            blockers.append("DATA_QUALITY_EVIDENCE_MISSING")
        else:
            blockers.extend(item.dataset_quality.blockers)
            manifest = item.dataset_provenance
            binding = None if manifest is None else (
                item.candidate_id, item.version, item.artifact_sha256, manifest.manifest_sha256,
            )
            if binding not in verified_dataset_bindings:
                blockers.append("DATASET_PROVENANCE_UNVERIFIED")
        assessed.append((item, q_value, tuple(blockers)))
    eligible = sorted(
        (row for row in assessed if not row[2]),
        key=lambda row: (row[1], row[0].pbo, -row[0].oos_sharpe, row[0].max_drawdown, row[0].candidate_id),
    )
    ranks = {row[0].candidate_id: index for index, row in enumerate(eligible, 1)}
    return tuple(
        RankedCandidate(item.candidate_id, q, item.pbo, item.oos_sharpe,
                        not blockers, blockers, ranks.get(item.candidate_id), False)
        for item, q, blockers in sorted(assessed, key=lambda row: (
            0 if not row[2] else 1, ranks.get(row[0].candidate_id, 10**9), row[1], row[0].candidate_id
        ))
    )


def rank_candidates(
    candidates: Sequence[ResearchCandidate], *,
    family_attestation: ExperimentFamilyAttestation | None = None,
    family_verifier: Callable[..., bool] | None = None,
    now: datetime | None = None,
    false_discovery_rate: float = 0.05,
    max_pbo: float = 0.20,
    max_drawdown: float = 0.35,
    min_observations: int = 100,
    family_complete: bool = False,
    dataset_provenance_verifier: Callable[[str, bytes, str], bool] | None = None,
    allowed_dataset_providers: frozenset[str] | None = None,
) -> tuple[RankedCandidate, ...]:
    """Rank only when an independent signer attests to the complete experiment family.

    The legacy caller-supplied boolean is intentionally not accepted as evidence.
    """
    if family_complete is True:
        raise PermissionError("family_complete布尔标志不是可验证的完整性证明")
    if family_attestation is None or family_verifier is None or now is None:
        raise PermissionError("策略排名必须提供独立签名的完整实验族证明")
    verify_experiment_family_attestation(
        candidates, family_attestation, verifier=family_verifier, now=now,
    )
    verified_bindings = _verified_dataset_bindings(
        candidates, verifier=dataset_provenance_verifier,
        allowed_providers=allowed_dataset_providers, as_of=now,
    )
    return _rank_candidates_core(
        candidates, false_discovery_rate=false_discovery_rate,
        max_pbo=max_pbo, max_drawdown=max_drawdown,
        min_observations=min_observations, verified_dataset_bindings=verified_bindings,
    )


@dataclass(frozen=True)
class ResearchAdmissionApproval:
    approver_id: str
    role: str
    nonce: str
    issued_at: datetime
    expires_at: datetime
    signature: str


class ResearchAdmissionLedger:
    """Append-only, two-distinct-person research admission; never an execution grant."""

    REQUIRED_ROLES = ("RESEARCH_APPROVER", "RISK_APPROVER")

    def __init__(self, database: str | Path, *, verifier: Callable[..., bool], timeout: float = 10.0):
        if not callable(verifier):
            raise ValueError("必须注入独立审批签名验证器")
        self.database, self.verifier, self.timeout = str(database), verifier, _positive_timeout(timeout)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS research_admissions(
                candidate_id TEXT PRIMARY KEY, version TEXT NOT NULL, artifact_sha256 TEXT NOT NULL,
                evidence_sha256 TEXT NOT NULL, approval_digest TEXT NOT NULL,
                approvers_json TEXT NOT NULL, admitted_at TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS research_admission_nonces(
                approver_id TEXT NOT NULL, nonce TEXT NOT NULL, approval_digest TEXT NOT NULL,
                consumed_at TEXT NOT NULL, PRIMARY KEY(approver_id, nonce))""")
            for table in ("research_admissions", "research_admission_nonces"):
                for action in ("UPDATE", "DELETE"):
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table.lower()}_no_{action.lower()}
                        BEFORE {action} ON {table}
                        BEGIN SELECT RAISE(ABORT,'research admission evidence is immutable'); END""")

    def _db(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return _Session(db)

    @staticmethod
    def _canonical(payload: dict) -> bytes:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode("utf-8")

    def admit(self, candidate: ResearchCandidate, approvals: Sequence[ResearchAdmissionApproval],
              *, now: datetime, ranking: RankedCandidate,
              family_candidates: Sequence[ResearchCandidate] | None = None,
              family_attestation: ExperimentFamilyAttestation | None = None,
              family_verifier: Callable[..., bool] | None = None,
              false_discovery_rate: float = 0.05, max_pbo: float = 0.20,
              max_drawdown: float = 0.35, min_observations: int = 100,
              dataset_provenance_verifier: Callable[[str, bytes, str], bool] | None = None,
              allowed_dataset_providers: frozenset[str] | None = None) -> str:
        if not isinstance(candidate, ResearchCandidate) or not isinstance(ranking, RankedCandidate):
            raise PermissionError("候选或排名证据类型无效")
        if family_candidates is None or family_attestation is None or family_verifier is None:
            raise PermissionError("研究准入必须重新验证完整实验族签名证明")
        try:
            verify_experiment_family_attestation(
                family_candidates, family_attestation, verifier=family_verifier, now=now,
            )
            verified_bindings = _verified_dataset_bindings(
                family_candidates, verifier=dataset_provenance_verifier,
                allowed_providers=allowed_dataset_providers, as_of=now,
            )
            expected_rows = _rank_candidates_core(
                family_candidates, false_discovery_rate=false_discovery_rate,
                max_pbo=max_pbo, max_drawdown=max_drawdown,
                min_observations=min_observations, verified_dataset_bindings=verified_bindings,
            )
        except (ValueError, PermissionError) as exc:
            raise PermissionError("实验族完整性或重新排名验证失败") from exc
        matches = [item for item in family_candidates if item == candidate]
        expected_ranking = next((row for row in expected_rows if row.candidate_id == candidate.candidate_id), None)
        if len(matches) != 1 or expected_ranking is None or ranking != expected_ranking:
            raise PermissionError("候选不属于已签名实验族，或排名与完整实验族重算结果不一致")
        if (ranking.candidate_id != candidate.candidate_id
                or type(ranking.eligible) is not bool or ranking.eligible is not True
                or type(ranking.executable) is not bool or ranking.executable is not False
                or not isinstance(ranking.blockers, tuple)
                or any(not isinstance(item, str) or not item for item in ranking.blockers)):
            raise PermissionError("候选未通过完整研究准入门槛")
        # A ranking object must not be reusable for a different revision of the
        # same candidate. Re-evaluate every candidate-local gate independently;
        # only the family-wide FDR adjustment is accepted from the family ranking.
        if (isinstance(ranking.pbo, bool) or not isinstance(ranking.pbo, Real)
                or isinstance(ranking.oos_sharpe, bool) or not isinstance(ranking.oos_sharpe, Real)
                or not math.isfinite(float(ranking.pbo))
                or not math.isfinite(float(ranking.oos_sharpe))
                or ranking.pbo != candidate.pbo or ranking.oos_sharpe != candidate.oos_sharpe
                or ranking.blockers or isinstance(ranking.adjusted_p_value, bool)
                or not isinstance(ranking.adjusted_p_value, Real)
                or not math.isfinite(float(ranking.adjusted_p_value))
                or not candidate.p_value <= ranking.adjusted_p_value <= 1.0
                or isinstance(ranking.rank, bool) or not isinstance(ranking.rank, int)
                or ranking.rank < 1):
            raise PermissionError("排名证据与候选版本不一致或不完整")
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now必须为带时区时间")
        if not isinstance(approvals, Sequence) or len(approvals) != 2 or any(
            not isinstance(item, ResearchAdmissionApproval) for item in approvals
        ):
            raise PermissionError("必须提供两份独立人工审批")
        if any(not isinstance(item.role, str) or not item.role for item in approvals):
            raise PermissionError("审批角色无效")
        for item in approvals:
            try:
                _canonical_identifier(item.approver_id, "approver_id", limit=256)
            except ValueError as exc:
                raise PermissionError("approver_id无效") from exc
        if {item.role for item in approvals} != set(self.REQUIRED_ROLES):
            raise PermissionError("必须分别由研究审批人与风险审批人批准")
        if len({item.approver_id for item in approvals}) != 2:
            raise PermissionError("双人审批身份必须互不相同")
        instant = now.astimezone(timezone.utc)
        approval_rows = []
        for approval in approvals:
            for name, value, limit in (
                ("approver_id", approval.approver_id, 256),
                ("nonce", approval.nonce, 256),
                ("signature", approval.signature, 8192),
            ):
                try:
                    _canonical_identifier(value, name, limit=limit)
                except ValueError as exc:
                    raise PermissionError(f"{name}无效") from exc
            if not isinstance(approval.issued_at, datetime) or not isinstance(approval.expires_at, datetime):
                raise PermissionError("审批时间无效")
            if approval.issued_at.tzinfo is None or approval.expires_at.tzinfo is None:
                raise PermissionError("审批时间必须带时区")
            issued, expires = approval.issued_at.astimezone(timezone.utc), approval.expires_at.astimezone(timezone.utc)
            if issued > instant or expires <= instant or expires <= issued:
                raise PermissionError("审批尚未生效或已过期")
            payload = {
                "candidate_id": candidate.candidate_id, "version": candidate.version,
                "artifact_sha256": candidate.artifact_sha256, "evidence_sha256": candidate.evidence_sha256,
                "approver_id": approval.approver_id, "role": approval.role, "nonce": approval.nonce,
                "issued_at": issued.isoformat(), "expires_at": expires.isoformat(),
            }
            canonical = self._canonical(payload)
            try:
                verified = self.verifier(approver_id=approval.approver_id, role=approval.role,
                                         canonical_payload=canonical, signature=approval.signature)
            except Exception as exc:
                raise PermissionError("人工审批签名验证异常") from exc
            if verified is not True:
                raise PermissionError("人工审批签名或身份验证失败")
            approval_rows.append((approval, sha256(canonical + approval.signature.encode()).hexdigest()))
        combined = sha256(self._canonical(sorted((row[1] for row in approval_rows))).strip()).hexdigest()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                for approval, digest in approval_rows:
                    db.execute("INSERT INTO research_admission_nonces VALUES(?,?,?,?)",
                               (approval.approver_id, approval.nonce, digest, instant.isoformat()))
                db.execute("INSERT INTO research_admissions VALUES(?,?,?,?,?,?,?)", (
                    candidate.candidate_id, candidate.version, candidate.artifact_sha256,
                    candidate.evidence_sha256, combined,
                    json.dumps(sorted(item.approver_id for item in approvals)),
                    instant.isoformat(),
                ))
                db.commit()
            except sqlite3.IntegrityError as exc:
                db.rollback()
                raise PermissionError("候选已准入或审批nonce已使用，拒绝重复提交") from exc
            except Exception:
                db.rollback()
                raise
        return combined


class _Session:
    def __init__(self, db): self.db = db
    def __enter__(self): return self.db
    def __exit__(self, typ, value, tb): self.db.close()

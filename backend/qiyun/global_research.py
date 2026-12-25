"""Governed global algorithm discovery and experiment orchestration.

The platform accepts provenance-tagged discoveries and schedules experiments,
but never executes untrusted discovered code. A separately deployed, trusted
runner must be injected. All outputs are research-only and non-executable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from math import isfinite
from numbers import Real
import json
from pathlib import Path
import sqlite3
import secrets
from typing import Callable, Mapping, Protocol, Sequence
from urllib.parse import urlparse

from .dataset_provenance import SignedDatasetManifest

FAMILIES = (
    "factor", "momentum", "mean_reversion", "trend", "statistical_arbitrage",
    "portfolio_optimization", "risk_model", "machine_learning", "deep_learning",
    "regime_detection", "reinforcement_learning", "nlp_event", "etf_allocation",
    "execution", "alternative_data", "other",
)

# Unknown/restricted licenses are deliberately not runnable.
LICENSE_POLICIES = {
    "MIT": "RESEARCH_AND_MODIFY", "BSD-2-Clause": "RESEARCH_AND_MODIFY",
    "BSD-3-Clause": "RESEARCH_AND_MODIFY", "Apache-2.0": "RESEARCH_AND_MODIFY",
    "GPL-2.0": "RESEARCH_REVIEW_REQUIRED", "GPL-3.0": "RESEARCH_REVIEW_REQUIRED",
    "AGPL-3.0": "RESEARCH_REVIEW_REQUIRED", "CC-BY-4.0": "RESEARCH_ONLY",
    "CC-BY-SA-4.0": "RESEARCH_REVIEW_REQUIRED", "CC-BY-NC-4.0": "RESEARCH_ONLY",
    "PROPRIETARY": "NO_REUSE", "UNKNOWN": "BLOCKED",
}


def _aware(value: datetime, name: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}必须是带时区时间")
    return value.astimezone(timezone.utc).isoformat()


def _text(value: object, name: str, limit: int = 2048) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value.strip()) > limit
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError(f"{name}不能为空、不得包含控制字符且长度不得超过{limit}")
    return value.strip()


def _timeout_seconds(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("timeout必须为有限正数")
    try:
        seconds = float(value)
    except (OverflowError, TypeError, ValueError):
        raise ValueError("timeout必须为有限正数") from None
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout必须为有限正数")
    return seconds


def _digest(value: object, name: str) -> str:
    result = _text(value, name, 64).lower()
    if len(result) != 64 or any(c not in "0123456789abcdef" for c in result):
        raise ValueError(f"{name}必须为SHA-256")
    return result


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class AlgorithmDiscovery:
    title: str
    family: str
    source_uri: str
    source_kind: str
    license_id: str
    discovered_at: datetime
    abstract_sha256: str
    discovered_by: str
    tags: tuple[str, ...] = ()

    def __post_init__(self):
        _text(self.title, "title", 512)
        if self.family not in FAMILIES:
            raise ValueError("不支持的算法分类")
        uri = _text(self.source_uri, "source_uri", 2048)
        parsed_uri = urlparse(uri)
        import re
        valid_doi = bool(re.fullmatch(r"doi:10\.\d{4,9}/\S+", uri, flags=re.IGNORECASE))
        valid_https = (parsed_uri.scheme == "https" and bool(parsed_uri.hostname)
                       and parsed_uri.username is None and parsed_uri.password is None)
        try:
            if parsed_uri.port is not None and not 1 <= parsed_uri.port <= 65535:
                valid_https = False
        except ValueError:
            valid_https = False
        if not (valid_doi or valid_https):
            raise ValueError("来源必须为有效的HTTPS URL（含主机且不得含用户凭据）或规范DOI")
        if self.source_kind not in {"PAPER", "REPOSITORY", "INSTITUTIONAL_RESEARCH", "PATENT", "PUBLICATION", "MANUAL"}:
            raise ValueError("source_kind无效")
        _text(self.license_id, "license_id", 128)
        _aware(self.discovered_at, "discovered_at")
        _digest(self.abstract_sha256, "abstract_sha256")
        _text(self.discovered_by, "discovered_by", 128)
        if (not isinstance(self.tags, tuple) or any(
                not isinstance(x, str) or not x.strip() or x != x.strip() or len(x) > 64
                or any(ord(char) < 32 or ord(char) == 127 for char in x)
                for x in self.tags
        )):
            raise ValueError("tags必须为规范化的非空字符串元组")

    @property
    def discovery_id(self) -> str:
        canonical = _json({"title": self.title, "family": self.family, "source_uri": self.source_uri,
                           "source_kind": self.source_kind, "license_id": self.license_id,
                           "abstract_sha256": self.abstract_sha256})
        return sha256(canonical.encode()).hexdigest()

    @property
    def license_status(self) -> str:
        return LICENSE_POLICIES.get(self.license_id, "BLOCKED")

    @property
    def implementation_allowed(self) -> bool:
        # Only licenses explicitly permitting modification may enter automatic implementation.
        return self.license_status == "RESEARCH_AND_MODIFY"


@dataclass(frozen=True)
class DatasetManifest:
    dataset_id: str
    content_sha256: str
    cutoff: datetime
    license_id: str
    point_in_time: bool
    survivorship_free: bool
    includes_delisted: bool
    timezone_name: str
    frequency: str
    provenance_manifest: SignedDatasetManifest | None = None

    def __post_init__(self):
        _text(self.dataset_id, "dataset_id", 128)
        _digest(self.content_sha256, "content_sha256")
        _aware(self.cutoff, "cutoff")
        _text(self.license_id, "license_id", 128)
        if any(type(x) is not bool for x in (self.point_in_time, self.survivorship_free, self.includes_delisted)):
            raise ValueError("数据质量标志必须为bool")
        _text(self.timezone_name, "timezone_name", 64)
        if self.frequency not in {"tick", "1m", "5m", "15m", "30m", "60m", "daily", "weekly", "monthly", "event"}:
            raise ValueError("不支持的数据频率")
        if self.provenance_manifest is not None:
            if not isinstance(self.provenance_manifest, SignedDatasetManifest):
                raise ValueError("provenance_manifest必须为SignedDatasetManifest")
            if (self.provenance_manifest.dataset_id != self.dataset_id
                    or self.provenance_manifest.dataset_sha256 != self.content_sha256
                    or self.provenance_manifest.available_through > self.cutoff):
                raise ValueError("签名数据来源清单与数据集ID、内容摘要或点时截止时间不一致")

    @property
    def research_eligible(self) -> bool:
        licensed = self.license_id in {"licensed-internal", "MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "CC-BY-4.0"}
        return self.point_in_time and self.survivorship_free and self.includes_delisted and licensed


@dataclass(frozen=True)
class ExperimentJob:
    job_id: str
    candidate_id: str
    dataset: DatasetManifest
    config_sha256: str
    seed: int
    created_at: datetime
    status: str
    result: Mapping | None = None
    error_code: str | None = None
    executable: bool = False


class TrustedExperimentRunner(Protocol):
    def __call__(self, *, candidate_id: str, dataset: DatasetManifest,
                 config: Mapping, seed: int) -> Mapping: ...


class ResearchExperimentQueue:
    """Durable SQLite queue; only trusted injected runners execute experiments."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0,
                 dataset_provenance_verifier: Callable[[str, bytes, str], bool] | None = None,
                 trusted_dataset_providers: frozenset[str] = frozenset(),
                 require_experiment_recorder: bool = True):
        if not isinstance(database, (str, Path)):
            raise TypeError("研究队列database必须为str或Path")
        raw_database = str(database)
        if (not raw_database or not raw_database.strip() or raw_database != raw_database.strip()
                or raw_database == ":memory:" or raw_database.startswith("file:")):
            raise ValueError("研究队列必须使用规范的持久化SQLite文件路径")
        self.database = str(Path(raw_database).expanduser().resolve())
        self.timeout = _timeout_seconds(timeout)
        if dataset_provenance_verifier is not None and not callable(dataset_provenance_verifier):
            raise ValueError("dataset_provenance_verifier必须为可调用的独立验证器")
        if (not isinstance(trusted_dataset_providers, frozenset)
                or any(not isinstance(item, str) or not item or item != item.strip()
                       for item in trusted_dataset_providers)):
            raise ValueError("trusted_dataset_providers必须为规范化frozenset")
        if dataset_provenance_verifier is not None and not trusted_dataset_providers:
            raise ValueError("配置数据签名验证器时必须提供可信provider allowlist")
        if not isinstance(require_experiment_recorder, bool):
            raise TypeError("require_experiment_recorder必须为bool")
        self.dataset_provenance_verifier = dataset_provenance_verifier
        self.trusted_dataset_providers = trusted_dataset_providers
        self.require_experiment_recorder = require_experiment_recorder
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS research_jobs(
                job_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL, dataset_json TEXT NOT NULL,
                config_json TEXT NOT NULL, config_sha256 TEXT NOT NULL, seed INTEGER NOT NULL,
                created_at TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','BLOCKED')),
                result_json TEXT, error_code TEXT, worker_id TEXT, updated_at TEXT NOT NULL, lease_until TEXT, lease_token TEXT);
              CREATE TABLE IF NOT EXISTS research_job_events(
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, action TEXT NOT NULL,
                actor TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
              CREATE TRIGGER IF NOT EXISTS research_job_events_no_update BEFORE UPDATE ON research_job_events
                BEGIN SELECT RAISE(ABORT,'research job events are append-only'); END;
              CREATE TRIGGER IF NOT EXISTS research_job_events_no_delete BEFORE DELETE ON research_job_events
                BEGIN SELECT RAISE(ABORT,'research job events are append-only'); END;
              CREATE TRIGGER IF NOT EXISTS research_jobs_identity_no_update
                BEFORE UPDATE OF job_id,candidate_id,dataset_json,config_json,config_sha256,seed,created_at
                ON research_jobs
                BEGIN SELECT RAISE(ABORT,'research job identity and dataset evidence are immutable'); END;
              CREATE TRIGGER IF NOT EXISTS research_jobs_no_delete BEFORE DELETE ON research_jobs
                BEGIN SELECT RAISE(ABORT,'research jobs are retained for audit'); END;
            """)
            columns = {r[1] for r in db.execute("PRAGMA table_info(research_jobs)")}
            if "lease_until" not in columns:
                db.execute("ALTER TABLE research_jobs ADD COLUMN lease_until TEXT")
            if "lease_token" not in columns:
                db.execute("ALTER TABLE research_jobs ADD COLUMN lease_token TEXT")

    def _db(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return _Session(db)

    def _verify_dataset_provenance(self, dataset: DatasetManifest, *, required: bool = False):
        manifest = dataset.provenance_manifest
        if manifest is None:
            if required:
                raise PermissionError("登记研究实验必须提供签名点时数据来源清单")
            return None
        if self.dataset_provenance_verifier is None or not self.trusted_dataset_providers:
            raise PermissionError("签名数据来源清单缺少独立验证器或可信provider allowlist")
        if not manifest.verify(
                self.dataset_provenance_verifier,
                expected_dataset_sha256=dataset.content_sha256,
                as_of=dataset.cutoff,
                allowed_providers=self.trusted_dataset_providers):
            raise PermissionError("签名数据来源清单验证失败，拒绝研究准入")
        return manifest

    @staticmethod
    def _dataset_json(d: DatasetManifest) -> str:
        provenance = None
        if d.provenance_manifest is not None:
            m = d.provenance_manifest
            provenance = {
                "provider_id": m.provider_id, "dataset_id": m.dataset_id,
                "snapshot_id": m.snapshot_id, "dataset_sha256": m.dataset_sha256,
                "schema_sha256": m.schema_sha256,
                "retrieved_at": _aware(m.retrieved_at, "retrieved_at"),
                "available_through": _aware(m.available_through, "available_through"),
                "signer_key_id": m.signer_key_id, "signature": m.signature,
            }
        payload = {"dataset_id": d.dataset_id, "content_sha256": d.content_sha256,
          "cutoff": _aware(d.cutoff, "cutoff"), "license_id": d.license_id,
          "point_in_time": d.point_in_time, "survivorship_free": d.survivorship_free,
          "includes_delisted": d.includes_delisted, "timezone_name": d.timezone_name,
          "frequency": d.frequency}
        # Preserve the pre-provenance canonical encoding for legacy jobs so an
        # identical enqueue replay remains idempotent after this additive schema.
        if provenance is not None:
            payload["provenance_manifest"] = provenance
        return _json(payload)

    @staticmethod
    def _dataset_from_json(raw: Mapping) -> DatasetManifest:
        provenance_raw = raw.get("provenance_manifest")
        provenance = None
        if provenance_raw is not None:
            provenance = SignedDatasetManifest(
                provider_id=provenance_raw["provider_id"],
                dataset_id=provenance_raw["dataset_id"],
                snapshot_id=provenance_raw["snapshot_id"],
                dataset_sha256=provenance_raw["dataset_sha256"],
                schema_sha256=provenance_raw["schema_sha256"],
                retrieved_at=datetime.fromisoformat(provenance_raw["retrieved_at"]),
                available_through=datetime.fromisoformat(provenance_raw["available_through"]),
                signer_key_id=provenance_raw["signer_key_id"],
                signature=provenance_raw["signature"],
            )
        return DatasetManifest(
            raw["dataset_id"], raw["content_sha256"], datetime.fromisoformat(raw["cutoff"]),
            raw["license_id"], raw["point_in_time"], raw["survivorship_free"],
            raw["includes_delisted"], raw["timezone_name"], raw["frequency"], provenance,
        )

    def enqueue(self, *, job_id: str, candidate_id: str, dataset: DatasetManifest,
                config: Mapping, seed: int, created_at: datetime) -> ExperimentJob:
        jid, cid = _text(job_id, "job_id", 128), _text(candidate_id, "candidate_id", 128)
        actor_time = _aware(created_at, "created_at")
        if not isinstance(dataset, DatasetManifest) or not dataset.research_eligible:
            raise PermissionError("数据集未通过点时、幸存者偏差、退市证券或许可准入检查")
        self._verify_dataset_provenance(dataset)
        if dataset.cutoff > created_at:
            raise ValueError("数据截止时间晚于实验创建时间")
        if not isinstance(config, Mapping):
            raise ValueError("config必须为映射")
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1:
            raise ValueError("seed必须为uint32")
        cfg = _json(dict(config)); digest = sha256(cfg.encode()).hexdigest()
        ds = self._dataset_json(dataset)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (jid,)).fetchone()
            if prior:
                expected = (cid, ds, cfg, digest, seed, actor_time)
                actual = tuple(prior[k] for k in ("candidate_id", "dataset_json", "config_json", "config_sha256", "seed", "created_at"))
                if expected != actual:
                    db.rollback(); raise ValueError("job_id幂等冲突")
                db.commit(); return self.get(jid)
            db.execute("INSERT INTO research_jobs(job_id,candidate_id,dataset_json,config_json,config_sha256,seed,created_at,status,result_json,error_code,worker_id,updated_at,lease_until) VALUES(?,?,?,?,?,?,?,'QUEUED',NULL,NULL,NULL,?,NULL)",
                       (jid, cid, ds, cfg, digest, seed, actor_time, actor_time))
            enqueue_evidence = {
                "dataset_id": dataset.dataset_id,
                "dataset_sha256": dataset.content_sha256,
                "config_sha256": digest,
                "dataset_provenance_manifest_sha256": (
                    dataset.provenance_manifest.manifest_sha256
                    if dataset.provenance_manifest is not None else None
                ),
            }
            db.execute("INSERT INTO research_job_events(job_id,action,actor,payload_json,created_at) VALUES(?,?,?,?,?)",
                       (jid, "ENQUEUED", "research-orchestrator", _json(enqueue_evidence), actor_time))
            db.commit()
        return self.get(jid)

    def get(self, job_id: str) -> ExperimentJob:
        jid = _text(job_id, "job_id", 128)
        with self._db() as db:
            row = db.execute("SELECT * FROM research_jobs WHERE job_id=?", (jid,)).fetchone()
        if row is None: raise KeyError("研究任务不存在")
        raw = json.loads(row["dataset_json"])
        ds = self._dataset_from_json(raw)
        return ExperimentJob(row["job_id"], row["candidate_id"], ds, row["config_sha256"], row["seed"],
          datetime.fromisoformat(row["created_at"]), row["status"], json.loads(row["result_json"]) if row["result_json"] else None,
          row["error_code"], False)

    def run_one(self, *, worker_id: str, runner: TrustedExperimentRunner, now: datetime,
                lease_seconds: int = 300, experiment_recorder: object | None = None,
                clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                worker_liveness_verifier: Callable[[str, str], bool] | None = None) -> ExperimentJob | None:
        worker = _text(worker_id, "worker_id", 128); stamp = _aware(now, "now")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ValueError("lease_seconds必须为正整数")
        if not callable(runner): raise TypeError("必须注入可信实验运行器")
        if not callable(clock): raise TypeError("clock必须为可调用对象")
        if worker_liveness_verifier is not None and not callable(worker_liveness_verifier):
            raise TypeError("worker_liveness_verifier必须为可调用对象")
        if self.require_experiment_recorder and experiment_recorder is None:
            raise PermissionError(
                "研究队列默认要求ResearchExperimentRecorder；未登记到实验族库存的运行不得执行"
            )
        if experiment_recorder is not None:
            from .research_experiment_pipeline import ResearchExperimentRecorder
            if not isinstance(experiment_recorder, ResearchExperimentRecorder):
                raise TypeError("experiment_recorder必须为ResearchExperimentRecorder实例")
        from datetime import timedelta
        lease_until = _aware(now + timedelta(seconds=lease_seconds), "lease_until")
        lease_token = secrets.token_hex(32)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_jobs WHERE status='QUEUED' OR (status='RUNNING' AND lease_until IS NOT NULL AND lease_until<=?) ORDER BY created_at,job_id LIMIT 1", (stamp,)).fetchone()
            if row is None:
                db.commit(); return None
            reclaimed = row["status"] == "RUNNING"
            if reclaimed:
                prior_worker = row["worker_id"]
                prior_token = row["lease_token"]
                # Lease expiry is only a timeout, not proof that the old process
                # stopped. Reclaim requires an independent authority to confirm
                # the exact worker/lease is no longer executing.
                if (not isinstance(prior_worker, str) or not prior_worker
                        or not isinstance(prior_token, str) or not prior_token
                        or worker_liveness_verifier is None):
                    db.commit()
                    return None
                try:
                    confirmed_stopped = worker_liveness_verifier(prior_worker, prior_token)
                except Exception as exc:
                    db.rollback()
                    raise PermissionError("旧Worker存活状态验证失败；拒绝接管过期租约") from exc
                if confirmed_stopped is not False:
                    db.commit()
                    return None
            db.execute("UPDATE research_jobs SET status='RUNNING',worker_id=?,updated_at=?,lease_until=?,lease_token=? WHERE job_id=?", (worker, stamp, lease_until, lease_token, row["job_id"]))
            attempt_evidence = {
                "lease_token_sha256": sha256(lease_token.encode()).hexdigest(),
                "lease_until": lease_until,
            }
            if reclaimed:
                prior_token = row["lease_token"]
                attempt_evidence.update({
                    "previous_worker_id": row["worker_id"],
                    "previous_lease_until": row["lease_until"],
                    "previous_lease_token_sha256": (
                        sha256(prior_token.encode()).hexdigest()
                        if isinstance(prior_token, str) and prior_token else None
                    ),
                    "previous_research_experiment_id": (
                        sha256(f"{row['job_id']}|{prior_token}".encode("utf-8")).hexdigest()
                        if isinstance(prior_token, str) and prior_token else None
                    ),
                    "previous_attempt_commit_fenced": True,
                })
            db.execute("INSERT INTO research_job_events(job_id,action,actor,payload_json,created_at) VALUES(?,?,?,?,?)",
              (row["job_id"], "LEASE_RECLAIMED" if reclaimed else "CLAIMED",
               worker, _json(attempt_evidence), stamp))
            db.commit()
        research_experiment_id = None
        try:
            dataset_raw = json.loads(row["dataset_json"])
            ds = self._dataset_from_json(dataset_raw)
            signed_dataset_manifest = self._verify_dataset_provenance(
                ds, required=experiment_recorder is not None)
            config = json.loads(row["config_json"])

            def execute_validated():
                result = runner(candidate_id=row["candidate_id"], dataset=ds, config=config, seed=row["seed"])
                if not isinstance(result, Mapping):
                    raise ValueError("runner result must be a mapping")
                # Require the runner to echo provenance; prevents detached result attachment.
                if (result.get("dataset_sha256") != ds.content_sha256
                        or result.get("config_sha256") != row["config_sha256"]
                        or result.get("dataset_cutoff") != _aware(ds.cutoff, "dataset_cutoff")
                        or result.get("seed") != row["seed"]):
                    raise ValueError("runner provenance mismatch")
                metrics = result.get("metrics")
                required_metrics = {"observations", "fold_count", "oos_sharpe", "max_drawdown", "total_return", "turnover", "cost_bps"}
                if not isinstance(metrics, Mapping) or set(metrics) != required_metrics:
                    raise ValueError("runner metrics schema mismatch")
                for key in ("observations", "fold_count"):
                    if isinstance(metrics[key], bool) or not isinstance(metrics[key], int) or metrics[key] <= 0:
                        raise ValueError(f"invalid metric: {key}")
                if metrics["fold_count"] > metrics["observations"]:
                    raise ValueError("fold_count不得超过observations")
                for key in ("oos_sharpe", "max_drawdown", "total_return", "turnover", "cost_bps"):
                    value = metrics[key]
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        raise ValueError(f"invalid metric: {key}")
                    from math import isfinite
                    if not isfinite(value):
                        raise ValueError(f"non-finite metric: {key}")
                if not 0 <= metrics["max_drawdown"] <= 1 or metrics["total_return"] <= -1 or metrics["turnover"] < 0 or metrics["cost_bps"] < 0:
                    raise ValueError("runner metrics out of range")
                bound_result = dict(result)
                bound_result["queue_job_id"] = row["job_id"]
                bound_result["queue_lease_token_sha256"] = sha256(lease_token.encode()).hexdigest()
                if signed_dataset_manifest is not None:
                    bound_result["dataset_provenance_manifest"] = {
                        "provider_id": signed_dataset_manifest.provider_id,
                        "dataset_id": signed_dataset_manifest.dataset_id,
                        "snapshot_id": signed_dataset_manifest.snapshot_id,
                        "dataset_sha256": signed_dataset_manifest.dataset_sha256,
                        "schema_sha256": signed_dataset_manifest.schema_sha256,
                        "retrieved_at": _aware(signed_dataset_manifest.retrieved_at, "retrieved_at"),
                        "available_through": _aware(signed_dataset_manifest.available_through, "available_through"),
                        "signer_key_id": signed_dataset_manifest.signer_key_id,
                        "signature": signed_dataset_manifest.signature,
                        "manifest_sha256": signed_dataset_manifest.manifest_sha256,
                    }
                return bound_result

            if experiment_recorder is not None:
                run_method = experiment_recorder.run_experiment
                algorithm_registry = experiment_recorder.algorithm_registry
                candidate = algorithm_registry.get(row["candidate_id"])
                if not isinstance(candidate.code_sha256, str) or not candidate.code_sha256:
                    raise ValueError("研究候选缺少已登记代码摘要，禁止登记实验")
                # Each lease attempt is a distinct statistical trial. This ensures
                # a reclaimed attempt is not silently overwritten by its successor.
                research_experiment_id = sha256(
                    f"{row['job_id']}|{lease_token}".encode("utf-8")
                ).hexdigest()
                result = run_method(
                    row["candidate_id"], execute=execute_validated,
                    family_id=candidate.family, experiment_id=research_experiment_id,
                    dataset_sha256=ds.content_sha256, dataset_cutoff=ds.cutoff,
                    config_sha256=row["config_sha256"],
                    artifact_sha256=candidate.code_sha256, created_by=worker,
                    execution_context={
                        "queue_job_id": row["job_id"],
                        "worker_id": worker,
                        "lease_token_sha256": sha256(lease_token.encode()).hexdigest(),
                        "lease_until": lease_until,
                        "dataset_provenance_manifest_sha256": (
                            signed_dataset_manifest.manifest_sha256
                            if signed_dataset_manifest is not None else ""
                        ),
                        "dataset_provenance_provider_id": signed_dataset_manifest.provider_id,
                        "dataset_provenance_dataset_id": signed_dataset_manifest.dataset_id,
                        "dataset_provenance_snapshot_id": signed_dataset_manifest.snapshot_id,
                        "dataset_provenance_dataset_sha256": signed_dataset_manifest.dataset_sha256,
                        "dataset_provenance_schema_sha256": signed_dataset_manifest.schema_sha256,
                        "dataset_provenance_retrieved_at": _aware(signed_dataset_manifest.retrieved_at, "retrieved_at"),
                        "dataset_provenance_available_through": _aware(signed_dataset_manifest.available_through, "available_through"),
                        "dataset_provenance_signer_key_id": signed_dataset_manifest.signer_key_id,
                        "dataset_provenance_signature": signed_dataset_manifest.signature,
                    },
                )
            else:
                result = execute_validated()
            encoded = _json(dict(result))
            final_status, error = "SUCCEEDED", None
        except Exception as exc:  # persist a safe code, never arbitrary exception text
            encoded, final_status, error = None, "FAILED", type(exc).__name__
        completed_at = _aware(clock(), "completed_at")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT status,worker_id,lease_token FROM research_jobs WHERE job_id=?", (row["job_id"],)).fetchone()
            if (current is None or current["status"] != "RUNNING"
                    or current["worker_id"] != worker or current["lease_token"] != lease_token):
                db.rollback(); raise RuntimeError("研究任务租约状态冲突")
            db.execute("UPDATE research_jobs SET status=?,result_json=?,error_code=?,updated_at=?,lease_until=NULL,lease_token=NULL WHERE job_id=?",
              (final_status, encoded, error, completed_at, row["job_id"]))
            db.execute("INSERT INTO research_job_events(job_id,action,actor,payload_json,created_at) VALUES(?,?,?,?,?)",
              (row["job_id"], final_status, worker, _json({
                  "error_code": error,
                  "lease_token_sha256": sha256(lease_token.encode()).hexdigest(),
                  "research_experiment_id": research_experiment_id,
              }), completed_at))
            db.commit()
        return self.get(row["job_id"])

    def events(self, job_id: str) -> tuple[dict, ...]:
        with self._db() as db:
            rows = db.execute("SELECT action,actor,payload_json,created_at FROM research_job_events WHERE job_id=? ORDER BY event_id", (_text(job_id, "job_id", 128),)).fetchall()
        return tuple({"action": r["action"], "actor": r["actor"], "payload": json.loads(r["payload_json"]), "created_at": r["created_at"]} for r in rows)


class _Session:
    def __init__(self, db): self.db = db
    def __enter__(self): return self.db
    def __exit__(self, typ, value, tb):
        try:
            if typ is not None: self.db.rollback()
        finally: self.db.close()

class GlobalAlgorithmDiscoveryInbox:
    """Persistent, deduplicated intake for discoveries from any public/licensed connector."""
    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        self.database, self.timeout = str(database), _timeout_seconds(timeout)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS algorithm_discoveries(
              discovery_id TEXT PRIMARY KEY, title TEXT NOT NULL, family TEXT NOT NULL,
              source_uri TEXT NOT NULL, source_kind TEXT NOT NULL, license_id TEXT NOT NULL,
              license_status TEXT NOT NULL, abstract_sha256 TEXT NOT NULL, discovered_by TEXT NOT NULL,
              discovered_at TEXT NOT NULL, tags_json TEXT NOT NULL, implementation_allowed INTEGER NOT NULL)""")

    def _db(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return _Session(db)

    def ingest(self, discovery: AlgorithmDiscovery) -> str:
        if not isinstance(discovery, AlgorithmDiscovery):
            raise TypeError("必须提供AlgorithmDiscovery")
        did = discovery.discovery_id
        values = (did, discovery.title, discovery.family, discovery.source_uri, discovery.source_kind,
          discovery.license_id, discovery.license_status, discovery.abstract_sha256, discovery.discovered_by,
          _aware(discovery.discovered_at, "discovered_at"), _json(discovery.tags), int(discovery.implementation_allowed))
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM algorithm_discoveries WHERE discovery_id=?", (did,)).fetchone()
            if prior:
                actual = tuple(prior[k] for k in ("discovery_id", "title", "family", "source_uri", "source_kind", "license_id", "license_status", "abstract_sha256", "discovered_by", "discovered_at", "tags_json", "implementation_allowed"))
                if actual != values:
                    db.rollback(); raise ValueError("发现记录哈希冲突")
                db.commit(); return did
            db.execute("INSERT INTO algorithm_discoveries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", values)
            db.commit()
        return did

    def list(self, *, include_blocked: bool = True) -> tuple[dict, ...]:
        with self._db() as db:
            sql = "SELECT * FROM algorithm_discoveries" + ("" if include_blocked else " WHERE implementation_allowed=1") + " ORDER BY discovered_at,discovery_id"
            rows = db.execute(sql).fetchall()
        return tuple({"discovery_id": r["discovery_id"], "title": r["title"], "family": r["family"],
          "source_uri": r["source_uri"], "source_kind": r["source_kind"], "license_id": r["license_id"],
          "license_status": r["license_status"], "abstract_sha256": r["abstract_sha256"],
          "discovered_by": r["discovered_by"], "discovered_at": r["discovered_at"],
          "tags": tuple(json.loads(r["tags_json"])), "implementation_allowed": bool(r["implementation_allowed"])} for r in rows)

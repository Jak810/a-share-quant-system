"""Auditable, non-executable registry for global algorithm research candidates.

This module governs candidate provenance and lifecycle only. It does not fetch
papers, run backtests, approve production deployments, or connect to brokers.
Every artifact remains research-only; no method returns an execution permission.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Callable, Mapping

_STATES = {
    "DISCOVERED", "IMPLEMENTED", "EXPERIMENTED", "VALIDATED",
    "APPROVED", "RELEASE_CANDIDATE", "SUSPENDED", "RETIRED",
}
_HASH_LEN = 64
_MULTIPLE_TESTING_METHOD_VERSION = "cscv-pbo-v1"
# Only licenses explicitly approved for derivative implementation may pass this gate.
# Research access or public availability alone never grants code-reuse permission.
_IMPLEMENTATION_LICENSES = {"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0"}


def _text(value: object, field: str, limit: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{field}不能为空且长度不得超过{limit}")
    return value.strip()


def _hash(value: object, field: str) -> str:
    value = _text(value, field, 64).lower()
    if len(value) != _HASH_LEN or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{field}必须为64位SHA-256十六进制值")
    return value


def _time(value: object, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field}必须为带时区的datetime")
    return value.astimezone(timezone.utc).isoformat()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


@dataclass(frozen=True)
class AlgorithmCandidate:
    candidate_id: str
    name: str
    family: str
    source_uri: str
    source_license: str
    discovered_by: str
    state: str
    created_at: str
    updated_at: str
    code_sha256: str | None = None
    latest_experiment_id: str | None = None
    validation_sha256: str | None = None
    approver_id: str | None = None
    executable: bool = False


class AlgorithmResearchRegistry:
    """Append-only research governance registry; never grants trading authority."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0,
                 evidence_verifier: Callable[[str, str], bool] | None = None,
                 release_artifact_verifier: Callable[[str, str, str], bool] | None = None):
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout必须为正数")
        self.database = str(database)
        self.timeout = float(timeout)
        if evidence_verifier is not None and not callable(evidence_verifier):
            raise ValueError("evidence_verifier必须为可调用的独立验证器")
        self.evidence_verifier = evidence_verifier
        if release_artifact_verifier is not None and not callable(release_artifact_verifier):
            raise ValueError("release_artifact_verifier必须为可调用的独立验证器")
        self.release_artifact_verifier = release_artifact_verifier
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._session() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS algorithm_candidates(
                    candidate_id TEXT PRIMARY KEY, name TEXT NOT NULL, family TEXT NOT NULL,
                    source_uri TEXT NOT NULL, source_license TEXT NOT NULL,
                    discovered_by TEXT NOT NULL, state TEXT NOT NULL,
                    code_sha256 TEXT, latest_experiment_id TEXT,
                    validation_sha256 TEXT, approver_id TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS algorithm_experiments(
                    experiment_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES algorithm_candidates(candidate_id),
                    dataset_sha256 TEXT NOT NULL, dataset_cutoff TEXT NOT NULL,
                    config_sha256 TEXT NOT NULL, result_json TEXT NOT NULL,
                    created_by TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS algorithm_validations(
                    validation_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES algorithm_candidates(candidate_id),
                    report_sha256 TEXT NOT NULL, checks_json TEXT NOT NULL,
                    validated_by TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS algorithm_validation_evidence(
                    validation_id TEXT PRIMARY KEY REFERENCES algorithm_validations(validation_id),
                    manifest_json TEXT NOT NULL, manifest_sha256 TEXT NOT NULL, verifier_result TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS algorithm_validation_evidence_no_update BEFORE UPDATE ON algorithm_validation_evidence
                BEGIN SELECT RAISE(ABORT,'algorithm validation evidence is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_validation_evidence_no_delete BEFORE DELETE ON algorithm_validation_evidence
                BEGIN SELECT RAISE(ABORT,'algorithm validation evidence is immutable'); END;
                CREATE TABLE IF NOT EXISTS algorithm_approvals(
                    candidate_id TEXT PRIMARY KEY REFERENCES algorithm_candidates(candidate_id),
                    approver_id TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision='APPROVE'),
                    rationale TEXT NOT NULL, evidence_sha256 TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS algorithm_events(
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id TEXT NOT NULL,
                    from_state TEXT, to_state TEXT NOT NULL, actor_id TEXT NOT NULL,
                    event_type TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS algorithm_events_no_update BEFORE UPDATE ON algorithm_events
                BEGIN SELECT RAISE(ABORT,'algorithm events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_events_no_delete BEFORE DELETE ON algorithm_events
                BEGIN SELECT RAISE(ABORT,'algorithm events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_experiments_no_update BEFORE UPDATE ON algorithm_experiments
                BEGIN SELECT RAISE(ABORT,'algorithm experiments are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_experiments_no_delete BEFORE DELETE ON algorithm_experiments
                BEGIN SELECT RAISE(ABORT,'algorithm experiments are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_validations_no_update BEFORE UPDATE ON algorithm_validations
                BEGIN SELECT RAISE(ABORT,'algorithm validations are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_validations_no_delete BEFORE DELETE ON algorithm_validations
                BEGIN SELECT RAISE(ABORT,'algorithm validations are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_approvals_no_update BEFORE UPDATE ON algorithm_approvals
                BEGIN SELECT RAISE(ABORT,'algorithm approvals are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS algorithm_approvals_no_delete BEFORE DELETE ON algorithm_approvals
                BEGIN SELECT RAISE(ABORT,'algorithm approvals are immutable'); END;
            """)

    def _session(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return _DBSession(db)

    @staticmethod
    def _record(row: sqlite3.Row) -> AlgorithmCandidate:
        return AlgorithmCandidate(**dict(row), executable=False)

    @staticmethod
    def _event(db, cid, old, new, actor, kind, payload, now):
        db.execute("INSERT INTO algorithm_events(candidate_id,from_state,to_state,actor_id,event_type,payload,created_at) VALUES(?,?,?,?,?,?,?)",
                   (cid, old, new, actor, kind, _canonical(payload), now))

    def register(self, *, candidate_id: str, name: str, family: str,
                 source_uri: str, source_license: str, discovered_by: str,
                 discovered_at: datetime) -> AlgorithmCandidate:
        cid = _text(candidate_id, "candidate_id", 128)
        name, family = _text(name, "name"), _text(family, "family", 128)
        source_uri = _text(source_uri, "source_uri", 2048)
        license_text = _text(source_license, "source_license", 256)
        actor, now = _text(discovered_by, "discovered_by", 128), _time(discovered_at, "discovered_at")
        if not (source_uri.startswith("https://") or source_uri.startswith("doi:")):
            raise ValueError("source_uri必须为HTTPS或DOI标识")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT * FROM algorithm_candidates WHERE candidate_id=?", (cid,)).fetchone()
            if prior:
                expected = (name, family, source_uri, license_text, actor)
                actual = tuple(prior[k] for k in ("name", "family", "source_uri", "source_license", "discovered_by"))
                if expected != actual:
                    db.rollback(); raise ValueError("candidate_id已用于不同候选内容")
                db.commit(); return self._record(prior)
            db.execute("INSERT INTO algorithm_candidates(candidate_id,name,family,source_uri,source_license,discovered_by,state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                       (cid, name, family, source_uri, license_text, actor, "DISCOVERED", now, now))
            self._event(db, cid, None, "DISCOVERED", actor, "CANDIDATE_REGISTERED",
                        {"name": name, "family": family, "source_uri": source_uri, "source_license": license_text}, now)
            db.commit()
        return self.get(cid)

    def record_implementation(self, candidate_id: str, *, code_sha256: str, implementer_id: str,
                              implemented_at: datetime) -> AlgorithmCandidate:
        cid, code = _text(candidate_id, "candidate_id", 128), _hash(code_sha256, "code_sha256")
        actor, now = _text(implementer_id, "implementer_id", 128), _time(implemented_at, "implemented_at")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._require(db, cid, {"DISCOVERED"})
            if datetime.fromisoformat(now) < datetime.fromisoformat(row["created_at"]):
                db.rollback(); raise ValueError("实现时间不得早于候选发现时间")
            if row["source_license"] not in _IMPLEMENTATION_LICENSES:
                db.rollback()
                raise PermissionError(
                    "来源许可未明确允许自动衍生实现；UNKNOWN、research-only、CC类及专有许可必须先完成独立许可审查"
                )
            db.execute("UPDATE algorithm_candidates SET state='IMPLEMENTED',code_sha256=?,updated_at=? WHERE candidate_id=?", (code, now, cid))
            self._event(db, cid, row["state"], "IMPLEMENTED", actor, "IMPLEMENTATION_RECORDED", {
                "code_sha256": code, "source_license": row["source_license"],
                "license_gate": "EXPLICIT_DERIVATIVE_IMPLEMENTATION_ALLOWED"}, now)
            db.commit()
        return self.get(cid)

    def record_experiment(self, candidate_id: str, *, experiment_id: str,
                          dataset_sha256: str, dataset_cutoff: datetime,
                          config_sha256: str, result: Mapping,
                          created_by: str, created_at: datetime) -> AlgorithmCandidate:
        cid, eid = _text(candidate_id, "candidate_id", 128), _text(experiment_id, "experiment_id", 128)
        ds, cfg = _hash(dataset_sha256, "dataset_sha256"), _hash(config_sha256, "config_sha256")
        cutoff, now = _time(dataset_cutoff, "dataset_cutoff"), _time(created_at, "created_at")
        actor = _text(created_by, "created_by", 128)
        if not isinstance(result, Mapping):
            raise ValueError("result必须为映射")
        encoded = _canonical(dict(result))
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._require(db, cid, {"IMPLEMENTED", "EXPERIMENTED"})
            latest_experiment = db.execute(
                "SELECT created_at FROM algorithm_experiments WHERE candidate_id=? ORDER BY created_at DESC LIMIT 1",
                (cid,)
            ).fetchone()
            if latest_experiment and datetime.fromisoformat(now) < datetime.fromisoformat(latest_experiment["created_at"]):
                db.rollback(); raise ValueError("新实验时间不得早于既有实验记录时间")
            if datetime.fromisoformat(now) < datetime.fromisoformat(row["updated_at"]):
                db.rollback(); raise ValueError("实验时间不得早于候选最近一次生命周期变更时间")
            if cutoff > now:
                db.rollback(); raise ValueError("实验数据截止时间不得晚于实验创建时间")
            prior = db.execute("SELECT * FROM algorithm_experiments WHERE experiment_id=?", (eid,)).fetchone()
            if prior:
                same = (prior["candidate_id"], prior["dataset_sha256"], prior["dataset_cutoff"], prior["config_sha256"], prior["result_json"], prior["created_by"]) == (cid, ds, cutoff, cfg, encoded, actor)
                if not same:
                    db.rollback(); raise ValueError("experiment_id幂等冲突")
                db.commit(); return self.get(cid)
            db.execute("INSERT INTO algorithm_experiments(experiment_id,candidate_id,dataset_sha256,dataset_cutoff,config_sha256,result_json,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (eid, cid, ds, cutoff, cfg, encoded, actor, now))
            db.execute("UPDATE algorithm_candidates SET state='EXPERIMENTED',latest_experiment_id=?,updated_at=? WHERE candidate_id=?", (eid, now, cid))
            self._event(db, cid, row["state"], "EXPERIMENTED", actor, "EXPERIMENT_RECORDED",
                        {"experiment_id": eid, "dataset_sha256": ds, "dataset_cutoff": cutoff, "config_sha256": cfg}, now)
            db.commit()
        return self.get(cid)

    def record_validation(self, candidate_id: str, *, validation_id: str,
                          report_sha256: str, checks: Mapping[str, bool],
                          evidence_manifest: Mapping[str, str],
                          validated_by: str, validated_at: datetime) -> AlgorithmCandidate:
        cid, vid = _text(candidate_id, "candidate_id", 128), _text(validation_id, "validation_id", 128)
        report = _hash(report_sha256, "report_sha256")
        actor, now = _text(validated_by, "validated_by", 128), _time(validated_at, "validated_at")
        required = {"out_of_sample", "walk_forward", "cost_stress", "drawdown_stress",
                    "no_lookahead", "no_survivorship_bias", "no_data_leakage",
                    "multiple_testing_control", "reproducible"}
        if not isinstance(checks, Mapping) or set(checks) != required or any(type(v) is not bool for v in checks.values()):
            raise ValueError("checks必须完整覆盖所有研究验证门槛，且值为布尔值")
        if not all(checks.values()):
            raise ValueError("至少一项研究验证门槛未通过，禁止标记VALIDATED")
        if self.evidence_verifier is None:
            raise PermissionError("未配置可信的独立证据验证器，禁止进入VALIDATED")
        checks_digest = sha256(_canonical(dict(checks)).encode("utf-8")).hexdigest()
        required_manifest = {"candidate_id", "experiment_id", "code_sha256",
                             "dataset_sha256", "config_sha256", "report_sha256", "checks_sha256",
                             "multiple_testing_report_sha256", "multiple_testing_method_version"}
        if not isinstance(evidence_manifest, Mapping) or set(evidence_manifest) != required_manifest:
            raise ValueError("evidence_manifest字段必须完整且精确")
        manifest = {
            "candidate_id": _text(evidence_manifest["candidate_id"], "manifest.candidate_id", 128),
            "experiment_id": _text(evidence_manifest["experiment_id"], "manifest.experiment_id", 128),
            "code_sha256": _hash(evidence_manifest["code_sha256"], "manifest.code_sha256"),
            "dataset_sha256": _hash(evidence_manifest["dataset_sha256"], "manifest.dataset_sha256"),
            "config_sha256": _hash(evidence_manifest["config_sha256"], "manifest.config_sha256"),
            "report_sha256": _hash(evidence_manifest["report_sha256"], "manifest.report_sha256"),
            "checks_sha256": _hash(evidence_manifest["checks_sha256"], "manifest.checks_sha256"),
            "multiple_testing_report_sha256": _hash(
                evidence_manifest["multiple_testing_report_sha256"],
                "manifest.multiple_testing_report_sha256"),
            "multiple_testing_method_version": _text(
                evidence_manifest["multiple_testing_method_version"],
                "manifest.multiple_testing_method_version", 64),
        }
        if manifest["multiple_testing_method_version"] != _MULTIPLE_TESTING_METHOD_VERSION:
            raise ValueError("多重检验证据方法版本不受支持")
        if manifest["checks_sha256"] != checks_digest:
            raise ValueError("证据清单未绑定本次完整验证门槛结果")
        if manifest["candidate_id"] != cid or manifest["report_sha256"] != report:
            raise ValueError("证据清单与候选或验证报告摘要不匹配")
        manifest_json = _canonical(manifest)
        manifest_digest = sha256(manifest_json.encode("utf-8")).hexdigest()
        encoded = _canonical(dict(checks))
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._require(db, cid, {"EXPERIMENTED"})
            latest_experiment = db.execute(
                "SELECT experiment_id,dataset_sha256,config_sha256,created_at FROM algorithm_experiments WHERE candidate_id=? AND experiment_id=?",
                (cid, row["latest_experiment_id"])
            ).fetchone()
            if latest_experiment is None:
                db.rollback(); raise ValueError("缺少可绑定的实验记录")
            expected = (latest_experiment["experiment_id"], row["code_sha256"],
                        latest_experiment["dataset_sha256"], latest_experiment["config_sha256"])
            supplied = (manifest["experiment_id"], manifest["code_sha256"],
                        manifest["dataset_sha256"], manifest["config_sha256"])
            if supplied != expected:
                db.rollback(); raise ValueError("证据清单与候选代码、最新实验、数据集或配置摘要不一致")
            try:
                verified = self.evidence_verifier(manifest_json, manifest_digest)
            except Exception as exc:
                db.rollback(); raise PermissionError("独立证据验证器异常，验证失败关闭") from exc
            if verified is not True:
                db.rollback(); raise PermissionError("独立证据验证未通过，禁止进入VALIDATED")
            if latest_experiment and datetime.fromisoformat(now) < datetime.fromisoformat(latest_experiment["created_at"]):
                db.rollback(); raise ValueError("验证时间不得早于最新实验记录时间")
            vid_prior = db.execute("SELECT * FROM algorithm_validations WHERE validation_id=?", (vid,)).fetchone()
            if vid_prior:
                if (vid_prior["candidate_id"], vid_prior["report_sha256"], vid_prior["checks_json"], vid_prior["validated_by"]) != (cid, report, encoded, actor):
                    db.rollback(); raise ValueError("validation_id幂等冲突")
                db.commit(); return self.get(cid)
            db.execute("INSERT INTO algorithm_validations(validation_id,candidate_id,report_sha256,checks_json,validated_by,created_at) VALUES(?,?,?,?,?,?)",
                       (vid, cid, report, encoded, actor, now))
            db.execute("INSERT INTO algorithm_validation_evidence(validation_id,manifest_json,manifest_sha256,verifier_result) VALUES(?,?,?,?)",
                       (vid, manifest_json, manifest_digest, "VERIFIED"))
            db.execute("UPDATE algorithm_candidates SET state='VALIDATED',validation_sha256=?,updated_at=? WHERE candidate_id=?", (report, now, cid))
            self._event(db, cid, row["state"], "VALIDATED", actor, "VALIDATION_PASSED", {"validation_id": vid, "report_sha256": report, "checks": dict(checks)}, now)
            db.commit()
        return self.get(cid)

    def approve(self, candidate_id: str, *, approver_id: str, rationale: str,
                approved_at: datetime) -> AlgorithmCandidate:
        cid = _text(candidate_id, "candidate_id", 128)
        actor, why, now = _text(approver_id, "approver_id", 128), _text(rationale, "rationale", 2048), _time(approved_at, "approved_at")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._require(db, cid, {"VALIDATED"})
            latest_validation = db.execute(
                "SELECT validation_id,report_sha256,checks_json,created_at FROM algorithm_validations WHERE candidate_id=? ORDER BY created_at DESC,validation_id DESC LIMIT 1",
                (cid,)
            ).fetchone()
            if latest_validation and datetime.fromisoformat(now) < datetime.fromisoformat(latest_validation["created_at"]):
                db.rollback(); raise ValueError("批准时间不得早于验证记录时间")
            evidence_record = db.execute(
                "SELECT manifest_json,manifest_sha256,verifier_result FROM algorithm_validation_evidence "
                "WHERE validation_id=?", (latest_validation["validation_id"],)
            ).fetchone() if latest_validation else None
            if evidence_record is None or evidence_record["verifier_result"] != "VERIFIED":
                db.rollback(); raise PermissionError("缺少最新验证对应的独立不可变证据清单，禁止人工批准")
            if sha256(evidence_record["manifest_json"].encode("utf-8")).hexdigest() != evidence_record["manifest_sha256"]:
                db.rollback(); raise PermissionError("验证证据清单摘要不匹配，禁止人工批准")
            manifest = json.loads(evidence_record["manifest_json"])
            latest_experiment = db.execute(
                "SELECT experiment_id,dataset_sha256,config_sha256 FROM algorithm_experiments "
                "WHERE candidate_id=? AND experiment_id=?", (cid, row["latest_experiment_id"])
            ).fetchone()
            expected_manifest = {
                "candidate_id": cid, "experiment_id": latest_experiment["experiment_id"] if latest_experiment else None,
                "code_sha256": row["code_sha256"],
                "dataset_sha256": latest_experiment["dataset_sha256"] if latest_experiment else None,
                "config_sha256": latest_experiment["config_sha256"] if latest_experiment else None,
                "report_sha256": latest_validation["report_sha256"] if latest_validation else None,
                "checks_sha256": sha256(latest_validation["checks_json"].encode("utf-8")).hexdigest() if latest_validation else None,
                "multiple_testing_report_sha256": _hash(
                    manifest.get("multiple_testing_report_sha256"),
                    "manifest.multiple_testing_report_sha256"),
                "multiple_testing_method_version": _text(
                    manifest.get("multiple_testing_method_version"),
                    "manifest.multiple_testing_method_version", 64),
            }
            if expected_manifest["multiple_testing_method_version"] != _MULTIPLE_TESTING_METHOD_VERSION:
                db.rollback(); raise PermissionError("多重检验证据方法版本不受支持，禁止人工批准")
            if manifest != expected_manifest or row["validation_sha256"] != latest_validation["report_sha256"]:
                db.rollback(); raise PermissionError("验证证据与当前候选、最新实验或最新报告不一致，禁止人工批准")
            # Re-run the independent verifier at approval time. A persisted VERIFIED
            # flag is historical evidence, not proof that the external artifacts
            # remain available and unchanged at the moment of human approval.
            if self.evidence_verifier is None:
                db.rollback(); raise PermissionError("批准时缺少独立证据验证器，验证失败关闭")
            try:
                approval_verified = self.evidence_verifier(
                    evidence_record["manifest_json"], evidence_record["manifest_sha256"]
                )
            except Exception as exc:
                db.rollback(); raise PermissionError("批准时独立证据复核异常，验证失败关闭") from exc
            if approval_verified is not True:
                db.rollback(); raise PermissionError("批准时独立证据复核未通过，禁止人工批准")
            # Approval must be independent from every actor who performed
            # substantive research work on this candidate, not only its
            # discoverer and validator. Actor strings are audit labels, not
            # authenticated identities; production IAM remains a separate gate.
            prior_research_actors = {
                item[0] for item in db.execute(
                    "SELECT DISTINCT actor_id FROM algorithm_events "
                    "WHERE candidate_id=? AND event_type IN "
                    "('CANDIDATE_REGISTERED','IMPLEMENTATION_RECORDED','EXPERIMENT_RECORDED','VALIDATION_PASSED')",
                    (cid,)
                ).fetchall()
            }
            if actor in prior_research_actors:
                db.rollback()
                raise PermissionError("研究参与者不得批准自己参与研究的算法候选，必须由独立审批人批准")
            approval_evidence_hash = sha256(f"{cid}|{row['code_sha256']}|{row['validation_sha256']}|{actor}|{why}".encode()).hexdigest()
            db.execute("INSERT INTO algorithm_approvals(candidate_id,approver_id,decision,rationale,evidence_sha256,created_at) VALUES(?,?,?,?,?,?)",
                       (cid, actor, "APPROVE", why, approval_evidence_hash, now))
            db.execute("UPDATE algorithm_candidates SET state='APPROVED',approver_id=?,updated_at=? WHERE candidate_id=?", (actor, now, cid))
            self._event(db, cid, row["state"], "APPROVED", actor, "HUMAN_APPROVAL_RECORDED", {"rationale": why, "evidence_sha256": approval_evidence_hash, "validation_manifest_sha256": evidence_record["manifest_sha256"]}, now)
            db.commit()
        return self.get(cid)

    def mark_release_candidate(self, candidate_id: str, *, release_id: str,
                               artifact_sha256: str, actor_id: str,
                               created_at: datetime) -> AlgorithmCandidate:
        cid, rid = _text(candidate_id, "candidate_id", 128), _text(release_id, "release_id", 128)
        artifact = _hash(artifact_sha256, "artifact_sha256")
        actor, now = _text(actor_id, "actor_id", 128), _time(created_at, "created_at")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._require(db, cid, {"APPROVED"})
            approval = db.execute(
                "SELECT created_at FROM algorithm_approvals WHERE candidate_id=?", (cid,)
            ).fetchone()
            if approval and datetime.fromisoformat(now) < datetime.fromisoformat(approval["created_at"]):
                db.rollback(); raise ValueError("发布候选打包时间不得早于人工批准时间")
            if self.release_artifact_verifier is None:
                db.rollback(); raise PermissionError("缺少独立发布制品验证器，禁止登记发布候选")
            try:
                artifact_verified = self.release_artifact_verifier(cid, rid, artifact)
            except Exception as exc:
                db.rollback(); raise PermissionError("发布制品独立验证异常，验证失败关闭") from exc
            if artifact_verified is not True:
                db.rollback(); raise PermissionError("发布制品独立验证未通过，禁止登记发布候选")
            self._event(db, cid, row["state"], "RELEASE_CANDIDATE", actor, "RESEARCH_ARTIFACT_PACKAGED",
                        {"release_id": rid, "artifact_sha256": artifact, "production_deployed": False}, now)
            db.execute("UPDATE algorithm_candidates SET state='RELEASE_CANDIDATE',updated_at=? WHERE candidate_id=?", (now, cid))
            db.commit()
        return self.get(cid)

    def suspend(self, candidate_id: str, *, actor_id: str, reason: str, at: datetime) -> AlgorithmCandidate:
        return self._change_terminalish(candidate_id, actor_id, reason, at, "SUSPENDED")

    def retire(self, candidate_id: str, *, actor_id: str, reason: str, at: datetime) -> AlgorithmCandidate:
        return self._change_terminalish(candidate_id, actor_id, reason, at, "RETIRED")

    def _change_terminalish(self, candidate_id, actor_id, reason, at, target):
        cid, actor, why = _text(candidate_id, "candidate_id", 128), _text(actor_id, "actor_id", 128), _text(reason, "reason", 2048)
        now = _time(at, "at")
        with self._session() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM algorithm_candidates WHERE candidate_id=?", (cid,)).fetchone()
            if row is None: db.rollback(); raise KeyError("算法候选不存在")
            if row["state"] in {"RETIRED"}:
                db.commit(); return self._record(row)
            if datetime.fromisoformat(now) < datetime.fromisoformat(row["updated_at"]):
                db.rollback()
                raise ValueError("暂停或退役时间不得早于候选最近一次生命周期变更时间")
            db.execute("UPDATE algorithm_candidates SET state=?,updated_at=? WHERE candidate_id=?", (target, now, cid))
            self._event(db, cid, row["state"], target, actor, f"CANDIDATE_{target}", {"reason": why}, now)
            db.commit()
        return self.get(cid)

    @staticmethod
    def _require(db, cid, states):
        row = db.execute("SELECT * FROM algorithm_candidates WHERE candidate_id=?", (cid,)).fetchone()
        if row is None: raise KeyError("算法候选不存在")
        if row["state"] not in states: raise ValueError(f"候选状态{row['state']}不允许该操作")
        return row

    def get(self, candidate_id: str) -> AlgorithmCandidate:
        cid = _text(candidate_id, "candidate_id", 128)
        with self._session() as db:
            row = db.execute("SELECT * FROM algorithm_candidates WHERE candidate_id=?", (cid,)).fetchone()
        if row is None: raise KeyError("算法候选不存在")
        return self._record(row)

    def list_events(self, candidate_id: str) -> tuple[dict, ...]:
        cid = _text(candidate_id, "candidate_id", 128)
        with self._session() as db:
            rows = db.execute("SELECT * FROM algorithm_events WHERE candidate_id=? ORDER BY event_id", (cid,)).fetchall()
        return tuple({**dict(row), "payload": json.loads(row["payload"])} for row in rows)


class _DBSession:
    def __init__(self, db): self.db = db
    def __enter__(self): return self.db
    def __exit__(self, exc_type, exc, tb): self.db.close()

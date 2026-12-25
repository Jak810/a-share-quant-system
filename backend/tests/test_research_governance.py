from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
import tempfile
import unittest

from qiyun.data_quality import DatasetQualityEvidence
from qiyun.dataset_provenance import SignedDatasetManifest
from qiyun.experiment_registry import AppendOnlyExperimentRegistry, ExperimentInventoryEntry
from qiyun.algorithm_research import AlgorithmResearchRegistry
from qiyun.research_experiment_pipeline import ResearchExperimentRecorder
from qiyun.research_governance import (
    ExperimentFamilyAttestation, ResearchAdmissionApproval, ResearchAdmissionLedger,
    ResearchCandidate, attest_sealed_experiment_family, benjamini_hochberg,
    candidate_family_digest, rank_candidates, verify_experiment_family_attestation,
)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
H1, H2 = "a" * 64, "b" * 64


def candidate(candidate_id="alpha", **changes):
    values = dict(
        candidate_id=candidate_id, version="1.0.0", artifact_sha256=H1, evidence_sha256=H2,
        p_value=0.001, oos_sharpe=1.2, max_drawdown=0.15, observations=500, pbo=0.08,
        point_in_time=True, survivorship_free=True, includes_delisted=True,
        nested_walk_forward_passed=True, embargo_passed=True, cost_stress_passed=True,
        dataset_quality=DatasetQualityEvidence(
            dataset_sha256=H1, observation_count=500, duplicate_observation_count=0,
            missing_observation_count=0, invalid_price_volume_count=0,
            timestamp_regression_count=0, future_available_at_count=0,
            security_coverage_ratio=1.0, source_lineage_verified=True,
            corporate_actions_point_in_time=True, trading_calendar_verified=True),
    )
    values.update(changes)
    quality = values.get("dataset_quality")
    if quality is not None and "dataset_provenance" not in values:
        unsigned = SignedDatasetManifest(
            provider_id="licensed-vendor", dataset_id="daily-bars",
            snapshot_id="snapshot-test", dataset_sha256=quality.dataset_sha256,
            schema_sha256=H2, retrieved_at=NOW,
            available_through=NOW - timedelta(days=1),
            signer_key_id="dataset-test-key", signature="placeholder",
        )
        values["dataset_provenance"] = SignedDatasetManifest(
            provider_id=unsigned.provider_id, dataset_id=unsigned.dataset_id,
            snapshot_id=unsigned.snapshot_id, dataset_sha256=unsigned.dataset_sha256,
            schema_sha256=unsigned.schema_sha256, retrieved_at=unsigned.retrieved_at,
            available_through=unsigned.available_through,
            signer_key_id=unsigned.signer_key_id,
            signature=hashlib.sha256(unsigned.signed_payload()).hexdigest(),
        )
    return ResearchCandidate(**values)


def _dataset_verifier(key_id, payload, signature):
    return key_id == "dataset-test-key" and signature == hashlib.sha256(payload).hexdigest()


def _runner_barrier(family_id, inventory_sha256, experiment_count):
    from qiyun.research_governance import RunnerQuiescenceAttestation
    draft = RunnerQuiescenceAttestation(
        family_id=family_id, inventory_sha256=inventory_sha256,
        experiment_count=experiment_count, runner_inventory_sha256=H2,
        barrier_id="runner-barrier-" + family_id, active_run_count=0,
        signer_id="runner-controller", issued_at=NOW-timedelta(minutes=1),
        expires_at=NOW+timedelta(minutes=5), signature="pending",
    )
    return RunnerQuiescenceAttestation(
        family_id=draft.family_id, inventory_sha256=draft.inventory_sha256,
        experiment_count=draft.experiment_count,
        runner_inventory_sha256=draft.runner_inventory_sha256,
        barrier_id=draft.barrier_id, active_run_count=draft.active_run_count,
        signer_id=draft.signer_id, issued_at=draft.issued_at,
        expires_at=draft.expires_at,
        signature=hashlib.sha256(draft.canonical_payload()).hexdigest(),
    )


def _runner_barrier_verifier(**payload):
    return payload["signer_id"] == "runner-controller" and payload["signature"] == hashlib.sha256(
        payload["canonical_payload"]
    ).hexdigest()


def _rank(items, **kwargs):
    proof = ExperimentFamilyAttestation(
        family_id="test-family", inventory_sha256="e" * 64,
        experiment_count=len(items) + 3,
        candidate_set_sha256=candidate_family_digest(items),
        runner_barrier_sha256="f" * 64,
        signer_id="test-independent-auditor",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=5),
        signature="signed-test-proof",
    )
    provenance_verifier = kwargs.pop("dataset_provenance_verifier", _dataset_verifier)
    allowed_providers = kwargs.pop("allowed_dataset_providers", frozenset({"licensed-vendor"}))
    return rank_candidates(
        items, family_attestation=proof,
        family_verifier=lambda **payload: payload["signer_id"] == "test-independent-auditor"
            and payload["signature"] == "signed-test-proof",
        now=NOW, dataset_provenance_verifier=provenance_verifier,
        allowed_dataset_providers=allowed_providers, **kwargs,
    )


class RunnerQuiescenceAttestationTests(unittest.TestCase):
    def test_signed_barrier_binds_sealed_inventory_and_runner_registry(self):
        from qiyun.research_governance import verify_runner_quiescence_attestation
        barrier = _runner_barrier("family-q", H1, 12)
        digest = verify_runner_quiescence_attestation(
            barrier, family_id="family-q", inventory_sha256=H1,
            experiment_count=12, verifier=_runner_barrier_verifier, now=NOW,
        )
        self.assertEqual(len(digest), 64)
        with self.assertRaisesRegex(PermissionError, "不匹配"):
            verify_runner_quiescence_attestation(
                barrier, family_id="family-q", inventory_sha256=H2,
                experiment_count=12, verifier=_runner_barrier_verifier, now=NOW,
            )
        with self.assertRaises(PermissionError):
            verify_runner_quiescence_attestation(
                barrier, family_id="family-q", inventory_sha256=H1,
                experiment_count=12, verifier=lambda **_: False, now=NOW,
            )

    def test_runner_barrier_rejects_active_runs_and_expired_proofs(self):
        from qiyun.research_governance import (
            RunnerQuiescenceAttestation, verify_runner_quiescence_attestation,
        )
        with self.assertRaisesRegex(ValueError, "active_run_count"):
            RunnerQuiescenceAttestation(
                family_id="family-q", inventory_sha256=H1, experiment_count=1,
                runner_inventory_sha256=H2, barrier_id="barrier-q",
                active_run_count=1, signer_id="runner-controller",
                issued_at=NOW-timedelta(minutes=1),
                expires_at=NOW+timedelta(minutes=5), signature="signature",
            )
        expired = RunnerQuiescenceAttestation(
            family_id="family-q", inventory_sha256=H1, experiment_count=1,
            runner_inventory_sha256=H2, barrier_id="barrier-expired",
            active_run_count=0, signer_id="runner-controller",
            issued_at=NOW-timedelta(minutes=10),
            expires_at=NOW-timedelta(minutes=1), signature="signature",
        )
        with self.assertRaisesRegex(ValueError, "不得超过15分钟"):
            RunnerQuiescenceAttestation(
                family_id="family-q", inventory_sha256=H1, experiment_count=1,
                runner_inventory_sha256=H2, barrier_id="barrier-long-lived",
                active_run_count=0, signer_id="runner-controller",
                issued_at=NOW-timedelta(minutes=1),
                expires_at=NOW+timedelta(minutes=16), signature="signature",
            )
        with self.assertRaisesRegex(PermissionError, "过期"):
            verify_runner_quiescence_attestation(
                expired, family_id="family-q", inventory_sha256=H1,
                experiment_count=1, verifier=lambda **_: True, now=NOW,
            )
        future = RunnerQuiescenceAttestation(
            family_id="family-q", inventory_sha256=H1, experiment_count=1,
            runner_inventory_sha256=H2, barrier_id="barrier-future",
            active_run_count=0, signer_id="runner-controller",
            issued_at=NOW+timedelta(minutes=1),
            expires_at=NOW+timedelta(minutes=5), signature="signature",
        )
        with self.assertRaisesRegex(PermissionError, "尚未生效"):
            verify_runner_quiescence_attestation(
                future, family_id="family-q", inventory_sha256=H1,
                experiment_count=1, verifier=lambda **_: True, now=NOW,
            )


class BenjaminiHochbergTests(unittest.TestCase):
    def test_adjusted_values_are_monotone_in_sorted_p_value_order(self):
        self.assertEqual(benjamini_hochberg([0.01, 0.04, 0.03, 0.002]),
                         (0.02, 0.04, 0.04, 0.008))

    def test_rejects_empty_invalid_and_boolean_p_values(self):
        for values in ([], [True], [-0.1], [1.1], [float("nan")], ["0.01"]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                benjamini_hochberg(values)


class ExperimentFamilyAttestationTests(unittest.TestCase):
    def test_signed_attestation_binds_candidate_versions_and_p_values(self):
        from qiyun.research_governance import (
            ExperimentFamilyAttestation, candidate_family_digest,
            verify_experiment_family_attestation,
        )
        items = [candidate("alpha"), candidate("beta", p_value=0.02)]
        proof = ExperimentFamilyAttestation(
            family_id="family-2026-q4", inventory_sha256="c" * 64,
            experiment_count=17, candidate_set_sha256=candidate_family_digest(items),
            runner_barrier_sha256="f" * 64,
            signer_id="independent-audit-service", issued_at=NOW - timedelta(minutes=1),
            expires_at=NOW + timedelta(minutes=5), signature="signed-payload",
        )
        verified = verify_experiment_family_attestation(
            items, proof, now=NOW,
            verifier=lambda **kwargs: kwargs["signature"] == "signed-payload"
                and kwargs["signer_id"] == "independent-audit-service",
        )
        self.assertEqual(verified, "c" * 64)
        with self.assertRaises(PermissionError):
            verify_experiment_family_attestation(
                [candidate("alpha"), candidate("beta", p_value=0.03)], proof, now=NOW,
                verifier=lambda **kwargs: True,
            )
        with self.assertRaises(PermissionError):
            verify_experiment_family_attestation(
                [candidate("alpha", oos_sharpe=9.9), candidate("beta", p_value=0.02)],
                proof, now=NOW, verifier=lambda **kwargs: True,
            )

    def test_attestation_rejects_expired_or_unverified_signature(self):
        from qiyun.research_governance import (
            ExperimentFamilyAttestation, candidate_family_digest,
            verify_experiment_family_attestation,
        )
        items = [candidate()]
        proof = ExperimentFamilyAttestation(
            family_id="family-expired", inventory_sha256="d" * 64,
            experiment_count=2, candidate_set_sha256=candidate_family_digest(items),
            runner_barrier_sha256="f" * 64,
            signer_id="auditor", issued_at=NOW - timedelta(minutes=10),
            expires_at=NOW - timedelta(minutes=1), signature="signature",
        )
        with self.assertRaises(PermissionError):
            verify_experiment_family_attestation(items, proof, now=NOW, verifier=lambda **kwargs: True)
        live = ExperimentFamilyAttestation(
            family_id="family-live", inventory_sha256="d" * 64,
            experiment_count=2, candidate_set_sha256=candidate_family_digest(items),
            runner_barrier_sha256="f" * 64,
            signer_id="auditor", issued_at=NOW - timedelta(minutes=1),
            expires_at=NOW + timedelta(minutes=1), signature="signature",
        )
        with self.assertRaises(PermissionError):
            verify_experiment_family_attestation(items, live, now=NOW, verifier=lambda **kwargs: 1)


def _sealed_research_fixture(directory, family_id, outcomes):
    inventory = AppendOnlyExperimentRegistry(Path(directory) / "experiments.sqlite3")
    algorithm = AlgorithmResearchRegistry(Path(directory) / "algorithm.sqlite3")
    algorithm.register(
        candidate_id="algorithm-candidate", name="Governed research model",
        family=family_id, source_uri="https://example.org/research-model",
        source_license="MIT", discovered_by="researcher",
        discovered_at=NOW - timedelta(hours=2),
    )
    algorithm.record_implementation(
        "algorithm-candidate", code_sha256=H1, implementer_id="engineer",
        implemented_at=NOW - timedelta(hours=1),
    )
    recorder = ResearchExperimentRecorder(algorithm, inventory)
    for index, outcome in enumerate(outcomes, 1):
        experiment_id = f"trial-{index}"
        started = NOW - timedelta(minutes=30-index)
        finished = started + timedelta(minutes=1)
        common = dict(
            family_id=family_id, experiment_id=experiment_id,
            dataset_sha256=H2, dataset_cutoff=NOW - timedelta(days=1),
            config_sha256=H1, artifact_sha256=H1, created_by="runner",
        )
        if outcome == "ABANDONED":
            recorder.start_experiment(
                "algorithm-candidate", **common, started_at=started,
            )
            recorder.recover_abandoned(
                now=NOW, minimum_age=timedelta(minutes=5),
                is_running=lambda _: False,
            )
        else:
            moments = iter((started, finished))
            def execute():
                if outcome == "FAILED":
                    raise RuntimeError("synthetic failed trial")
                return {"metric": float(index)}
            try:
                recorder.run_experiment(
                    "algorithm-candidate", execute=execute,
                    clock=lambda: next(moments), **common,
                )
            except RuntimeError:
                if outcome != "FAILED":
                    raise
    return inventory, algorithm, recorder


class SealedExperimentRegistryAttestationTests(unittest.TestCase):
    def test_sealed_registry_inventory_produces_verifiable_family_attestation(self):
        with tempfile.TemporaryDirectory() as directory:
            registry, algorithm, recorder = _sealed_research_fixture(
                directory, "family-sealed", ("SUCCEEDED", "FAILED", "ABANDONED"),
            )
            sealed = registry.seal("family-sealed", now=NOW, minimum_experiments=3)
            items = [candidate()]
            proof = attest_sealed_experiment_family(
                registry, "family-sealed", items, recorder=recorder,
                runner_barrier=_runner_barrier("family-sealed", sealed.inventory_sha256, sealed.experiment_count),
                runner_barrier_verifier=_runner_barrier_verifier, now=NOW,
                signer_id="inventory-signer",
                signer=lambda **payload: hashlib.sha256(payload["canonical_payload"]).hexdigest(),
                issued_at=NOW - timedelta(minutes=1), expires_at=NOW + timedelta(minutes=5),
            )
            self.assertEqual(recorder.verify_family_inventory_parity("family-sealed"), 3)
            self.assertEqual(proof.inventory_sha256, sealed.inventory_sha256)
            self.assertEqual(proof.experiment_count, 3)
            digest = verify_experiment_family_attestation(
                items, proof, now=NOW,
                verifier=lambda **payload: payload["signature"] == hashlib.sha256(
                    payload["canonical_payload"]
                ).hexdigest(),
            )
            self.assertEqual(digest, sealed.inventory_sha256)

    def test_unsealed_or_insufficient_inventory_cannot_be_attested(self):
        with tempfile.TemporaryDirectory() as directory:
            registry, _, recorder = _sealed_research_fixture(
                directory, "family-small", ("SUCCEEDED",),
            )
            with self.assertRaises(PermissionError):
                attest_sealed_experiment_family(
                    registry, "missing", [candidate()], recorder=recorder,
                    runner_barrier=_runner_barrier("missing", "d" * 64, 1),
                    runner_barrier_verifier=_runner_barrier_verifier, now=NOW,
                    signer_id="signer", signer=lambda **payload: "signature",
                    issued_at=NOW, expires_at=NOW + timedelta(minutes=5),
                )
            sealed = registry.seal("family-small", now=NOW)
            with self.assertRaises(PermissionError):
                attest_sealed_experiment_family(
                    registry, "family-small", [candidate("one"), candidate("two")],
                    recorder=recorder,
                    runner_barrier=_runner_barrier("family-small", sealed.inventory_sha256, sealed.experiment_count),
                    runner_barrier_verifier=_runner_barrier_verifier, now=NOW,
                    signer_id="signer", signer=lambda **payload: "signature",
                    issued_at=NOW, expires_at=NOW + timedelta(minutes=5),
                )

    def test_attestation_rejects_unmirrored_algorithm_experiment(self):
        with tempfile.TemporaryDirectory() as directory:
            registry, algorithm, recorder = _sealed_research_fixture(
                directory, "family-sealed", ("SUCCEEDED", "FAILED", "ABANDONED"),
            )
            sealed = registry.seal("family-sealed", now=NOW, minimum_experiments=3)
            algorithm.record_experiment(
                "algorithm-candidate", experiment_id="unmirrored-trial",
                dataset_sha256=H2, dataset_cutoff=NOW - timedelta(days=1),
                config_sha256=H1,
                result={"candidate_id":"algorithm-candidate","outcome":"SUCCEEDED"},
                created_by="runner", created_at=NOW,
            )
            with self.assertRaisesRegex(PermissionError, "缺少持久化STARTED事件"):
                attest_sealed_experiment_family(
                    registry, "family-sealed", [candidate()], recorder=recorder,
                    runner_barrier=_runner_barrier("family-sealed", sealed.inventory_sha256, sealed.experiment_count),
                    runner_barrier_verifier=_runner_barrier_verifier, now=NOW,
                    signer_id="signer", signer=lambda **payload: "signature",
                    issued_at=NOW, expires_at=NOW + timedelta(minutes=5),
                )


class ExperimentFamilyAttestationExpiryTests(unittest.TestCase):
    def test_family_attestation_lifetime_is_capped_at_fifteen_minutes(self):
        with self.assertRaisesRegex(ValueError, "不得超过15分钟"):
            ExperimentFamilyAttestation(
                family_id="expiry-test", inventory_sha256="e" * 64,
                experiment_count=1, candidate_set_sha256="c" * 64,
                runner_barrier_sha256="f" * 64, signer_id="auditor",
                issued_at=NOW, expires_at=NOW + timedelta(minutes=15, seconds=1),
                signature="signed",
            )

    def test_verification_rejects_timezone_without_utc_offset(self):
        from datetime import tzinfo
        class NoOffset(tzinfo):
            def utcoffset(self, dt):
                return None
            def dst(self, dt):
                return None
        proof = ExperimentFamilyAttestation(
            family_id="expiry-test", inventory_sha256="e" * 64,
            experiment_count=1, candidate_set_sha256="c" * 64,
            runner_barrier_sha256="f" * 64, signer_id="auditor",
            issued_at=NOW, expires_at=NOW + timedelta(minutes=5),
            signature="signed",
        )
        with self.assertRaisesRegex(ValueError, "now必须为带时区时间"):
            verify_experiment_family_attestation(
                [candidate()], proof, verifier=lambda **kwargs: True,
                now=datetime(2026, 12, 23, 12, tzinfo=NoOffset()),
            )

    def test_exact_fifteen_minute_family_attestation_is_valid(self):
        proof = ExperimentFamilyAttestation(
            family_id="expiry-test", inventory_sha256="e" * 64,
            experiment_count=1, candidate_set_sha256="c" * 64,
            runner_barrier_sha256="f" * 64, signer_id="auditor",
            issued_at=NOW, expires_at=NOW + timedelta(minutes=15),
            signature="signed",
        )
        self.assertEqual(proof.expires_at - proof.issued_at, timedelta(minutes=15))


class ResearchRankingTests(unittest.TestCase):
    def test_corrects_entire_family_and_ranks_only_fully_eligible_candidates(self):
        items = [candidate("a", p_value=0.001), candidate("b", p_value=0.02),
                 candidate("c", p_value=0.04, survivorship_free=False)]
        ranked = {row.candidate_id: row for row in _rank(items, min_observations=100)}
        self.assertTrue(ranked["a"].eligible)
        self.assertTrue(ranked["b"].eligible)
        self.assertFalse(ranked["c"].eligible)
        self.assertIn("SURVIVORSHIP_BIAS_UNCONTROLLED", ranked["c"].blockers)
        self.assertFalse(any(row.executable for row in ranked.values()))

    def test_each_bias_and_validation_gate_blocks_candidate(self):
        item = candidate(point_in_time=False, includes_delisted=False,
                         nested_walk_forward_passed=False, embargo_passed=False,
                         cost_stress_passed=False, pbo=0.9, oos_sharpe=-0.1,
                         max_drawdown=0.8, observations=5)
        result = _rank([item], min_observations=100)[0]
        self.assertFalse(result.eligible)
        self.assertGreaterEqual(len(result.blockers), 8)

    def test_rejects_incomplete_multiple_testing_family(self):
        with self.assertRaises(PermissionError):
            rank_candidates([candidate()])


    def test_ranking_requires_signed_dataset_provenance_from_an_allowed_provider(self):
        item = candidate()
        missing = candidate(dataset_provenance=None)
        untrusted = _rank([item], allowed_dataset_providers=frozenset({"untrusted-vendor"}))[0]
        absent = _rank([missing])[0]
        self.assertIn("DATASET_PROVENANCE_UNVERIFIED", untrusted.blockers)
        self.assertIn("DATASET_PROVENANCE_UNVERIFIED", absent.blockers)
        self.assertFalse(untrusted.eligible)
        self.assertFalse(absent.eligible)

    def test_provenance_verification_cannot_leak_between_candidates_sharing_dataset_hash(self):
        from dataclasses import replace
        trusted = candidate("trusted")
        forged = candidate("forged")
        forged = replace(forged, dataset_provenance=replace(
            forged.dataset_provenance, signature="forged-signature",
        ))
        ranked = {row.candidate_id: row for row in _rank([trusted, forged])}
        self.assertTrue(ranked["trusted"].eligible)
        self.assertFalse(ranked["forged"].eligible)
        self.assertIn("DATASET_PROVENANCE_UNVERIFIED", ranked["forged"].blockers)

    def test_ranking_rejects_tampered_dataset_manifest_signature(self):
        from dataclasses import replace
        item = candidate()
        tampered = replace(item, dataset_provenance=replace(item.dataset_provenance, signature="forged"))
        result = _rank([tampered])[0]
        self.assertIn("DATASET_PROVENANCE_UNVERIFIED", result.blockers)
        self.assertFalse(result.eligible)

    def test_rejects_duplicate_candidate_ids(self):
        with self.assertRaises(ValueError):
            _rank([candidate("same"), candidate("same")])


class ResearchAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "research.sqlite3"
        self.ledger = ResearchAdmissionLedger(
            self.db, verifier=lambda **kwargs: kwargs["signature"] == "valid-signature"
        )
        self.item = candidate()
        self.ranking = _rank([self.item])[0]
        self.approvals = (
            ResearchAdmissionApproval("person-a", "RESEARCH_APPROVER", "nonce-a",
                                      NOW - timedelta(minutes=1), NOW + timedelta(minutes=5),
                                      "valid-signature"),
            ResearchAdmissionApproval("person-b", "RISK_APPROVER", "nonce-b",
                                      NOW - timedelta(minutes=1), NOW + timedelta(minutes=5),
                                      "valid-signature"),
        )

    def _admit(self, item, approvals, ranking):
        family = [item]
        proof = ExperimentFamilyAttestation(
            family_id="admission-test-family", inventory_sha256="f" * 64,
            experiment_count=4, candidate_set_sha256=candidate_family_digest(family),
            runner_barrier_sha256="f" * 64,
            signer_id="test-independent-auditor", issued_at=NOW - timedelta(minutes=1),
            expires_at=NOW + timedelta(minutes=5), signature="signed-test-proof",
        )
        return self.ledger.admit(
            item, approvals, now=NOW, ranking=ranking,
            family_candidates=family, family_attestation=proof,
            family_verifier=lambda **payload: payload["signer_id"] == "test-independent-auditor"
                and payload["signature"] == "signed-test-proof",
            dataset_provenance_verifier=_dataset_verifier,
            allowed_dataset_providers=frozenset({"licensed-vendor"}),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_two_distinct_roles_and_persists_admission(self):
        digest = self._admit(self.item, self.approvals, self.ranking)
        self.assertEqual(len(digest), 64)
        with self.assertRaises(PermissionError):
            self._admit(self.item, self.approvals, self.ranking)

    def test_rejects_same_person_or_wrong_roles(self):
        duplicate = (self.approvals[0], ResearchAdmissionApproval(
            "person-a", "RISK_APPROVER", "nonce-c", NOW, NOW + timedelta(minutes=5), "valid-signature"))
        with self.assertRaises(PermissionError):
            self._admit(self.item, duplicate, self.ranking)

    def test_rejects_failed_signature_and_expired_approval(self):
        bad = (self.approvals[0], ResearchAdmissionApproval(
            "person-b", "RISK_APPROVER", "nonce-b", NOW, NOW + timedelta(minutes=5), "bad"))
        with self.assertRaises(PermissionError):
            self._admit(self.item, bad, self.ranking)
        expired = (self.approvals[0], ResearchAdmissionApproval(
            "person-b", "RISK_APPROVER", "nonce-b", NOW - timedelta(minutes=10),
            NOW - timedelta(minutes=1), "valid-signature"))
        with self.assertRaises(PermissionError):
            self._admit(self.item, expired, self.ranking)

    def test_rejects_non_boolean_ranking_authority_flags(self):
        from dataclasses import replace
        for forged in (replace(self.ranking, eligible=1),
                       replace(self.ranking, executable=0)):
            with self.subTest(forged=forged), self.assertRaises(PermissionError):
                self._admit(self.item, self.approvals, forged)

    def test_rejects_malformed_rank_metric_types(self):
        from dataclasses import replace
        for forged in (replace(self.ranking, pbo=True),
                       replace(self.ranking, oos_sharpe=True),
                       replace(self.ranking, adjusted_p_value=True),
                       replace(self.ranking, blockers="")):
            with self.subTest(forged=forged), self.assertRaises(PermissionError):
                self._admit(self.item, self.approvals, forged)

    def test_rejects_ranking_reused_for_modified_candidate(self):
        modified = candidate(oos_sharpe=9.9)
        with self.assertRaises(PermissionError):
            self._admit(modified, self.approvals, self.ranking)

    def test_rejects_forged_eligible_rank_for_failed_local_quality_gate(self):
        from dataclasses import replace
        bad = candidate(point_in_time=False)
        forged = replace(self.ranking, candidate_id=bad.candidate_id, pbo=bad.pbo,
                         oos_sharpe=bad.oos_sharpe, blockers=())
        with self.assertRaises(PermissionError):
            self._admit(bad, self.approvals, forged)

    def test_cannot_admit_blocked_or_executable_candidate(self):
        blocked = _rank([candidate(point_in_time=False)])[0]
        with self.assertRaises(PermissionError):
            self._admit(candidate(point_in_time=False), self.approvals, blocked)
        executable = type(self.ranking)(**{**self.ranking.__dict__, "executable": True})
        with self.assertRaises(PermissionError):
            self._admit(self.item, self.approvals, executable)


if __name__ == "__main__":
    unittest.main()

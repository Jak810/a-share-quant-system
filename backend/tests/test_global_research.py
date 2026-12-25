from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import sqlite3
import unittest
import multiprocessing
from qiyun.global_research import (AlgorithmDiscovery, DatasetManifest, GlobalAlgorithmDiscoveryInbox,
    ResearchExperimentQueue)
from qiyun.algorithm_research import AlgorithmResearchRegistry
from qiyun.experiment_registry import AppendOnlyExperimentRegistry
from qiyun.research_experiment_pipeline import ResearchExperimentRecorder
from qiyun.dataset_provenance import SignedDatasetManifest
from qiyun.public_research_sources import CrossrefDiscoveryConnector, ArxivDiscoveryConnector, GitHubRepositoryDiscoveryConnector

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
H = 'a' * 64


def _competing_research_worker(database, worker_id, output):
    queue = ResearchExperimentQueue(database, require_experiment_recorder=False)
    def runner(**kw):
        import hashlib
        return {'dataset_sha256': kw['dataset'].content_sha256,
                'config_sha256': hashlib.sha256(b'{"x":1}').hexdigest(),
                'dataset_cutoff': kw['dataset'].cutoff.isoformat(), 'seed': kw['seed'],
                'metrics': {'observations': 120, 'fold_count': 3, 'oos_sharpe': 0.3,
                    'max_drawdown': 0.08, 'total_return': 0.04, 'turnover': 0.1, 'cost_bps': 5.0}}
    result = queue.run_one(worker_id=worker_id, runner=runner, now=NOW)
    output.put(None if result is None else result.job_id)

class GlobalResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'global.sqlite3'
        self.inbox = GlobalAlgorithmDiscoveryInbox(self.db)
        self.queue = ResearchExperimentQueue(
            self.db,
            dataset_provenance_verifier=lambda key, payload, signature:
                key == "provider-key-1" and signature == "trusted-signature",
            trusted_dataset_providers=frozenset({"provider-a"}),
            require_experiment_recorder=False,
        )
    def tearDown(self): self.tmp.cleanup()

    def test_research_queue_rejects_nonpersistent_database_aliases(self):
        for invalid in (":memory:", "file:shared?mode=memory&cache=shared", "", "  "):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ResearchExperimentQueue(invalid)
        with self.assertRaises(TypeError):
            ResearchExperimentQueue(None)

    def test_research_queue_canonicalizes_shared_database_path(self):
        same = ResearchExperimentQueue(self.db)
        self.assertEqual(same.database, str(self.db.resolve()))
        self.assertEqual(self.queue.database, same.database)

    def test_discovery_deduplicates_and_unknown_license_blocked(self):
        item = AlgorithmDiscovery('Transformer alpha', 'deep_learning', 'https://example.org/paper',
            'PAPER', 'UNKNOWN', NOW, H, 'crawler', ('time-series',))
        self.assertEqual(self.inbox.ingest(item), item.discovery_id)
        self.assertEqual(self.inbox.ingest(item), item.discovery_id)
        rows = self.inbox.list()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['license_status'], 'BLOCKED')
        self.assertFalse(rows[0]['implementation_allowed'])
        self.assertEqual(self.inbox.list(include_blocked=False), ())


    def test_crossref_connector_does_not_infer_missing_license(self):
        payload = b'{"message":{"items":[{"DOI":"10.1000/example","title":["Momentum strategy"],"abstract":"A momentum study"}]}}'
        found = CrossrefDiscoveryConnector(fetcher=lambda url, timeout: payload).search('momentum', limit=3)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].license_id, 'UNKNOWN')
        self.assertFalse(found[0].implementation_allowed)

    def test_arxiv_connector_parses_atom_metadata(self):
        payload = b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Transformer for time series</title><summary>Deep learning model</summary><link href="https://arxiv.org/abs/1234.5678" rel="alternate"/><category term="q-fin.ST"/></entry></feed>'
        found = ArxivDiscoveryConnector(fetcher=lambda url, timeout: payload).search('transformer')
        self.assertEqual(found[0].family, 'deep_learning')
        self.assertEqual(found[0].license_id, 'UNKNOWN')

    def test_github_connector_requires_spdx_license_for_automation(self):
        payload = b'{"items":[{"html_url":"https://github.com/example/repo","full_name":"example/repo","description":"XGBoost factor model","license":{"spdx_id":"MIT"},"topics":["quant"]}]}'
        found = GitHubRepositoryDiscoveryConnector(fetcher=lambda url, timeout: payload).search('quant')
        self.assertEqual(found[0].family, 'machine_learning')
        self.assertTrue(found[0].implementation_allowed)

    def test_public_connector_rejects_invalid_limits(self):
        with self.assertRaises(ValueError):
            CrossrefDiscoveryConnector(fetcher=lambda *_: b'{}').search('x', limit=0)


    def test_arxiv_connector_rejects_xml_entity_declarations(self):
        payload = b'<!DOCTYPE feed [<!ENTITY x "boom">]><feed xmlns="http://www.w3.org/2005/Atom" />'
        with self.assertRaises(ValueError):
            ArxivDiscoveryConnector(fetcher=lambda *_: payload).search('x')

    def test_invalid_source_and_family_rejected(self):
        with self.assertRaises(ValueError):
            AlgorithmDiscovery('x', 'not-a-family', 'http://bad', 'PAPER', 'MIT', NOW, H, 'x')

    def test_source_uri_requires_valid_https_authority_or_doi(self):
        for uri in ("https:example.org/paper", "https:///missing-host",
                    "https://user:password@example.org/paper", "https://example.org:99999/paper",
                    "doi:example", "doi:10.12"):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                AlgorithmDiscovery("x", "factor", uri, "PAPER", "MIT", NOW, H, "crawler")

    def test_valid_doi_source_is_accepted(self):
        item = AlgorithmDiscovery("x", "factor", "doi:10.1234/Example.1",
            "PAPER", "UNKNOWN", NOW, H, "crawler")
        self.assertEqual(item.source_uri, "doi:10.1234/Example.1")

    def manifest(self, **changes):
        fields = dict(dataset_id='cn-a-share-daily-v1', content_sha256=H, cutoff=NOW-timedelta(days=1),
            license_id='licensed-internal', point_in_time=True, survivorship_free=True,
            includes_delisted=True, timezone_name='Asia/Shanghai', frequency='daily')
        fields.update(changes)
        return DatasetManifest(**fields)

    def signed_provenance(self):
        cutoff = NOW - timedelta(days=1)
        return SignedDatasetManifest(
            provider_id="provider-a", dataset_id="cn-a-share-daily-v1",
            snapshot_id="snapshot-2026-12-21", dataset_sha256=H,
            schema_sha256="b" * 64, retrieved_at=NOW,
            available_through=cutoff, signer_key_id="provider-key-1",
            signature="trusted-signature",
        )

    def test_queue_requires_point_in_time_and_survivorship_free_dataset(self):
        with self.assertRaises(PermissionError):
            self.queue.enqueue(job_id='bad', candidate_id='alg', dataset=self.manifest(point_in_time=False),
                config={'x': 1}, seed=1, created_at=NOW)
        with self.assertRaises(PermissionError):
            self.queue.enqueue(job_id='bad2', candidate_id='alg', dataset=self.manifest(includes_delisted=False),
                config={'x': 1}, seed=1, created_at=NOW)

    def test_queue_is_idempotent_and_runner_must_echo_provenance(self):
        job = self.queue.enqueue(job_id='job-1', candidate_id='alg-1', dataset=self.manifest(),
            config={'window': 20}, seed=42, created_at=NOW)
        self.assertEqual(job.status, 'QUEUED')
        same = self.queue.enqueue(job_id='job-1', candidate_id='alg-1', dataset=self.manifest(),
            config={'window': 20}, seed=42, created_at=NOW)
        self.assertEqual(same.status, 'QUEUED')
        def runner(**kwargs):
            return {'dataset_sha256': kwargs['dataset'].content_sha256,
                    'config_sha256': __import__('hashlib').sha256(b'{"window":20}').hexdigest(),
                    'dataset_cutoff': kwargs['dataset'].cutoff.isoformat(), 'seed': kwargs['seed'],
                    'metrics': {'observations': 250, 'fold_count': 5, 'oos_sharpe': 0.7, 'max_drawdown': 0.12, 'total_return': 0.15, 'turnover': 0.4, 'cost_bps': 8.0}}
        done = self.queue.run_one(worker_id='worker-a', runner=runner, now=NOW)
        self.assertEqual(done.status, 'SUCCEEDED')
        self.assertFalse(done.executable)
        events = self.queue.events('job-1')
        self.assertEqual([x['action'] for x in events], ['ENQUEUED', 'CLAIMED', 'SUCCEEDED'])
        claimed = next(x for x in events if x['action'] == 'CLAIMED')
        self.assertEqual(len(claimed['payload']['lease_token_sha256']), 64)
        self.assertTrue(claimed['payload']['lease_until'])

    def test_signed_dataset_provenance_rejects_untrusted_signature(self):
        invalid = SignedDatasetManifest(
            provider_id="provider-a", dataset_id="cn-a-share-daily-v1",
            snapshot_id="snapshot-invalid", dataset_sha256=H,
            schema_sha256="b" * 64, retrieved_at=NOW,
            available_through=NOW - timedelta(days=1),
            signer_key_id="provider-key-1", signature="tampered-signature",
        )
        with self.assertRaisesRegex(PermissionError, "签名数据来源清单验证失败"):
            self.queue.enqueue(
                job_id="job-invalid-provenance", candidate_id="alg",
                dataset=self.manifest(provenance_manifest=invalid),
                config={"x": 1}, seed=1, created_at=NOW,
            )

    def test_dataset_provenance_must_bind_dataset_id_and_content_hash(self):
        wrong_id = SignedDatasetManifest(
            provider_id="provider-a", dataset_id="different-dataset",
            snapshot_id="snapshot-1", dataset_sha256=H,
            schema_sha256="b" * 64, retrieved_at=NOW,
            available_through=NOW - timedelta(days=1),
            signer_key_id="provider-key-1", signature="trusted-signature",
        )
        with self.assertRaisesRegex(ValueError, "数据集ID"):
            self.manifest(provenance_manifest=wrong_id)
        wrong_hash = SignedDatasetManifest(
            provider_id="provider-a", dataset_id="cn-a-share-daily-v1",
            snapshot_id="snapshot-2", dataset_sha256="c" * 64,
            schema_sha256="b" * 64, retrieved_at=NOW,
            available_through=NOW - timedelta(days=1),
            signer_key_id="provider-key-1", signature="trusted-signature",
        )
        with self.assertRaisesRegex(ValueError, "内容摘要"):
            self.manifest(provenance_manifest=wrong_hash)

    def test_queued_dataset_identity_and_signed_evidence_are_immutable(self):
        self.queue.enqueue(
            job_id="job-immutable", candidate_id="alg",
            dataset=self.manifest(provenance_manifest=self.signed_provenance()),
            config={"x": 1}, seed=1, created_at=NOW,
        )
        with sqlite3.connect(self.db) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "UPDATE research_jobs SET dataset_json=? WHERE job_id=?",
                    ('{}', "job-immutable"),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM research_jobs WHERE job_id=?", ("job-immutable",))

    def test_runner_provenance_mismatch_fails_closed(self):
        self.queue.enqueue(job_id='job-2', candidate_id='alg-2', dataset=self.manifest(),
            config={'x': 2}, seed=7, created_at=NOW)
        done = self.queue.run_one(worker_id='worker-b', runner=lambda **_: {'dataset_sha256': 'bad', 'config_sha256': 'bad'}, now=NOW)
        self.assertEqual(done.status, 'FAILED')
        self.assertEqual(done.error_code, 'ValueError')
        self.assertIsNone(done.result)


    def test_multiprocess_workers_claim_one_job_exactly_once(self):
        self.queue.enqueue(job_id='job-race', candidate_id='alg-race', dataset=self.manifest(),
            config={'x': 1}, seed=11, created_at=NOW)
        ctx = multiprocessing.get_context('fork')
        output = ctx.Queue()
        workers = [ctx.Process(target=_competing_research_worker, args=(str(self.db), f'w{i}', output)) for i in range(2)]
        for worker in workers: worker.start()
        for worker in workers: worker.join(10)
        self.assertTrue(all(worker.exitcode == 0 for worker in workers))
        claims = [output.get(timeout=2), output.get(timeout=2)]
        self.assertEqual(claims.count('job-race'), 1)
        self.assertEqual(claims.count(None), 1)
        self.assertEqual(self.queue.get('job-race').status, 'SUCCEEDED')

    def _experiment_recorder(self, candidate_id="candidate-queue"):
        root = Path(self.tmp.name)
        algorithm = AlgorithmResearchRegistry(root / "algorithm.sqlite3")
        algorithm.register(
            candidate_id=candidate_id, name="queue strategy", family="momentum",
            source_uri="https://example.org/queue-paper", source_license="MIT",
            discovered_by="researcher-a", discovered_at=NOW - timedelta(days=2),
        )
        algorithm.record_implementation(
            candidate_id, code_sha256=H, implementer_id="engineer-a",
            implemented_at=NOW - timedelta(days=1),
        )
        inventory = AppendOnlyExperimentRegistry(root / "inventory.sqlite3")
        return ResearchExperimentRecorder(algorithm, inventory)

    def test_queue_can_mirror_successful_runner_attempt_into_family_inventory(self):
        recorder = self._experiment_recorder()
        self.queue.enqueue(
            job_id="job-recorded", candidate_id="candidate-queue",
            dataset=self.manifest(provenance_manifest=self.signed_provenance()), config={"window": 20}, seed=42,
            created_at=NOW,
        )
        def runner(**kwargs):
            import hashlib
            return {
                "dataset_sha256": kwargs["dataset"].content_sha256,
                "config_sha256": hashlib.sha256(b'{"window":20}').hexdigest(),
                "dataset_cutoff": kwargs["dataset"].cutoff.isoformat(),
                "seed": kwargs["seed"],
                "metrics": {"observations": 250, "fold_count": 5,
                    "oos_sharpe": 0.7, "max_drawdown": 0.12,
                    "total_return": 0.15, "turnover": 0.4, "cost_bps": 8.0},
            }
        enqueue_event = self.queue.events("job-recorded")[0]
        self.assertEqual(
            enqueue_event["payload"]["dataset_provenance_manifest_sha256"],
            self.signed_provenance().manifest_sha256,
        )
        done = self.queue.run_one(
            worker_id="worker-recorded", runner=runner, now=NOW,
            experiment_recorder=recorder,
        )
        self.assertEqual(done.status, "SUCCEEDED")
        self.assertEqual(recorder.verify_family_inventory_parity("momentum"), 1)
        event = self.queue.events("job-recorded")[-1]
        self.assertEqual(event["action"], "SUCCEEDED")
        experiment_id = event["payload"]["research_experiment_id"]
        self.assertEqual(len(experiment_id), 64)
        start_event = recorder.get_start_event(experiment_id)
        context = start_event["payload"]["execution_context"]
        self.assertEqual(context["queue_job_id"], "job-recorded")
        self.assertEqual(context["worker_id"], "worker-recorded")
        self.assertEqual(len(context["lease_token_sha256"]), 64)
        self.assertEqual(len(context["dataset_provenance_manifest_sha256"]), 64)
        self.assertEqual(
            done.result["dataset_provenance_manifest"]["provider_id"], "provider-a"
        )
        recovered_manifest = recorder.dataset_provenance_for_candidate(
            "candidate-queue",
            verifier=self.queue.dataset_provenance_verifier,
            trusted_providers=frozenset({"provider-a"}),
            as_of=NOW,
        )
        self.assertEqual(
            recovered_manifest.manifest_sha256,
            self.signed_provenance().manifest_sha256,
        )

    def test_recorded_queue_rejects_dataset_without_signed_provenance_before_execution(self):
        recorder = self._experiment_recorder()
        self.queue.enqueue(
            job_id="job-no-provenance", candidate_id="candidate-queue",
            dataset=self.manifest(), config={"window": 20}, seed=44,
            created_at=NOW,
        )
        executed = []
        done = self.queue.run_one(
            worker_id="worker-recorded",
            runner=lambda **kwargs: executed.append(True) or {},
            now=NOW, experiment_recorder=recorder,
        )
        self.assertEqual(done.status, "FAILED")
        self.assertEqual(done.error_code, "PermissionError")
        self.assertEqual(executed, [])
        self.assertEqual(recorder.verify_family_inventory_parity("momentum"), 0)

    def test_signed_dataset_provenance_is_reverified_at_execution_time(self):
        recorder = self._experiment_recorder()
        self.queue.enqueue(
            job_id="job-revoked-provenance", candidate_id="candidate-queue",
            dataset=self.manifest(provenance_manifest=self.signed_provenance()),
            config={"window": 20}, seed=45, created_at=NOW,
        )
        self.queue.dataset_provenance_verifier = lambda *_: False
        executed = []
        done = self.queue.run_one(
            worker_id="worker-recorded",
            runner=lambda **kwargs: executed.append(True) or {},
            now=NOW, experiment_recorder=recorder,
        )
        self.assertEqual(done.status, "FAILED")
        self.assertEqual(done.error_code, "PermissionError")
        self.assertEqual(executed, [])
        self.assertEqual(recorder.verify_family_inventory_parity("momentum"), 0)

    def test_queue_records_runner_failure_in_family_inventory(self):
        recorder = self._experiment_recorder()
        self.queue.enqueue(
            job_id="job-recorded-failure", candidate_id="candidate-queue",
            dataset=self.manifest(provenance_manifest=self.signed_provenance()), config={"window": 20}, seed=43,
            created_at=NOW,
        )
        def runner(**kwargs):
            raise RuntimeError("synthetic queue runner failure")
        done = self.queue.run_one(
            worker_id="worker-recorded", runner=runner, now=NOW,
            experiment_recorder=recorder,
        )
        self.assertEqual(done.status, "FAILED")
        self.assertEqual(recorder.verify_family_inventory_parity("momentum"), 1)
        with sqlite3.connect(recorder.inventory_registry.database) as db:
            row = db.execute(
                "SELECT canonical_json FROM experiment_inventory WHERE family_id=?",
                ("momentum",),
            ).fetchone()
        import json
        self.assertEqual(json.loads(row[0])["outcome"], "FAILED")
        experiment_id = self.queue.events("job-recorded-failure")[-1]["payload"]["research_experiment_id"]
        with sqlite3.connect(recorder.algorithm_registry.database) as db:
            result_json = db.execute(
                "SELECT result_json FROM algorithm_experiments WHERE experiment_id=?",
                (experiment_id,),
            ).fetchone()[0]
        execution_context = json.loads(result_json)["_experiment_execution_context"]
        self.assertEqual(execution_context["dataset_provenance_provider_id"], "provider-a")
        self.assertEqual(execution_context["dataset_provenance_signature"], "trusted-signature")
        self.assertEqual(len(execution_context["dataset_provenance_manifest_sha256"]), 64)
        recovered_manifest = recorder.dataset_provenance_for_candidate(
            "candidate-queue",
            verifier=self.queue.dataset_provenance_verifier,
            trusted_providers=frozenset({"provider-a"}),
            as_of=NOW,
        )
        self.assertEqual(recovered_manifest.signature, "trusted-signature")

    def test_queue_requires_durable_experiment_recorder_by_default(self):
        strict_queue = ResearchExperimentQueue(Path(self.tmp.name) / "strict.sqlite3")
        strict_queue.enqueue(
            job_id="job-requires-recorder", candidate_id="candidate",
            dataset=self.manifest(), config={"window": 10}, seed=1,
            created_at=NOW,
        )
        executed = []
        with self.assertRaisesRegex(PermissionError, "默认要求ResearchExperimentRecorder"):
            strict_queue.run_one(
                worker_id="worker", runner=lambda **kwargs: executed.append(True) or {},
                now=NOW,
            )
        self.assertEqual(executed, [])
        self.assertEqual(strict_queue.get("job-requires-recorder").status, "QUEUED")

    def test_queue_rejects_structural_fake_recorder_before_claim(self):
        strict_queue = ResearchExperimentQueue(Path(self.tmp.name) / "fake-recorder.sqlite3")
        strict_queue.enqueue(
            job_id="job-fake-recorder", candidate_id="candidate",
            dataset=self.manifest(), config={"window": 10}, seed=2,
            created_at=NOW,
        )
        class FakeRecorder:
            algorithm_registry = object()
            def run_experiment(self, *args, **kwargs):
                raise AssertionError("fake recorder must never be invoked")
        with self.assertRaisesRegex(TypeError, "必须为ResearchExperimentRecorder实例"):
            strict_queue.run_one(
                worker_id="worker", runner=lambda **kwargs: {},
                now=NOW, experiment_recorder=FakeRecorder(),
            )
        self.assertEqual(strict_queue.get("job-fake-recorder").status, "QUEUED")

    def test_queue_completion_event_uses_actual_completion_timestamp(self):
        finished = NOW + timedelta(seconds=37)
        self.queue.enqueue(
            job_id="job-completion-clock", candidate_id="candidate-clock",
            dataset=self.manifest(), config={"x": 11}, seed=11,
            created_at=NOW,
        )
        def runner(**kwargs):
            import hashlib
            return {
                "dataset_sha256": kwargs["dataset"].content_sha256,
                "config_sha256": hashlib.sha256(b'{"x":11}').hexdigest(),
                "dataset_cutoff": kwargs["dataset"].cutoff.isoformat(),
                "seed": kwargs["seed"],
                "metrics": {
                    "observations": 20, "fold_count": 2, "oos_sharpe": 0.3,
                    "max_drawdown": 0.1, "total_return": 0.05,
                    "turnover": 0.2, "cost_bps": 5.0,
                },
            }
        result = self.queue.run_one(
            worker_id="worker-clock", runner=runner, now=NOW,
            clock=lambda: finished,
        )
        self.assertEqual(result.status, "SUCCEEDED")
        event = self.queue.events("job-completion-clock")[-1]
        self.assertEqual(event["action"], "SUCCEEDED")
        self.assertEqual(datetime.fromisoformat(event["created_at"]), finished)

    def test_empty_queue_returns_none(self):
        self.assertIsNone(self.queue.run_one(worker_id='worker', runner=lambda **_: {}, now=NOW))

    def test_running_job_lease_can_be_reclaimed_after_worker_crash(self):
        self.queue.enqueue(job_id='job-lease', candidate_id='alg-lease', dataset=self.manifest(),
            config={'x': 3}, seed=9, created_at=NOW)
        first = self.queue.run_one(worker_id='worker-crashed', runner=lambda **_: (_ for _ in ()).throw(RuntimeError('crash')),
            now=NOW, lease_seconds=5)
        self.assertEqual(first.status, 'FAILED')
        # A failed task is terminal; a separate queued task models a worker dying after claim.
        self.queue.enqueue(job_id='job-reclaim', candidate_id='alg-r', dataset=self.manifest(),
            config={'x': 4}, seed=10, created_at=NOW)
        # Claim directly to model process loss before completion.
        with self.queue._db() as db:
            db.execute("UPDATE research_jobs SET status='RUNNING',worker_id='dead',lease_until=?,lease_token=? WHERE job_id='job-reclaim'",
                ((NOW + timedelta(seconds=1)).isoformat(), "dead-worker-token"))
        result = self.queue.run_one(worker_id='worker-recovered', runner=lambda **kw: {
            'dataset_sha256': kw['dataset'].content_sha256,
            'config_sha256': __import__('hashlib').sha256(b'{"x":4}').hexdigest(),
            'dataset_cutoff': kw['dataset'].cutoff.isoformat(), 'seed': kw['seed'],
            'metrics': {'observations': 200, 'fold_count': 4, 'oos_sharpe': 0.4, 'max_drawdown': 0.1, 'total_return': 0.08, 'turnover': 0.2, 'cost_bps': 6.0}},
            now=NOW + timedelta(seconds=2),
            worker_liveness_verifier=lambda worker_id, lease_token: False)
        self.assertEqual(result.job_id, 'job-reclaim')
        self.assertEqual(result.status, 'SUCCEEDED')
        events = self.queue.events('job-reclaim')
        self.assertIn('LEASE_RECLAIMED', [x['action'] for x in events])
        reclaimed = next(x for x in events if x['action'] == 'LEASE_RECLAIMED')
        self.assertEqual(reclaimed['payload']['previous_worker_id'], 'dead')
        self.assertEqual(reclaimed['payload']['previous_lease_token_sha256'],
            __import__('hashlib').sha256(b'dead-worker-token').hexdigest())
        self.assertEqual(reclaimed['payload']['previous_research_experiment_id'],
            __import__('hashlib').sha256(b'job-reclaim|dead-worker-token').hexdigest())
        self.assertTrue(reclaimed['payload']['previous_attempt_commit_fenced'])
        self.assertEqual(len(reclaimed['payload']['lease_token_sha256']), 64)

    def test_expired_lease_fences_stale_worker_even_when_worker_id_is_reused(self):
        self.queue.enqueue(job_id='job-fenced', candidate_id='alg-fenced', dataset=self.manifest(provenance_manifest=self.signed_provenance()),
            config={'x': 5}, seed=17, created_at=NOW)

        def valid_result(**kw):
            import hashlib
            return {'dataset_sha256': kw['dataset'].content_sha256,
                    'config_sha256': hashlib.sha256(b'{"x":5}').hexdigest(),
                    'dataset_cutoff': kw['dataset'].cutoff.isoformat(), 'seed': kw['seed'],
                    'metrics': {'observations': 180, 'fold_count': 4, 'oos_sharpe': 0.45,
                        'max_drawdown': 0.09, 'total_return': 0.07, 'turnover': 0.2, 'cost_bps': 6.0}}

        recorder = self._experiment_recorder("alg-fenced")
        recovered = []
        def stale_runner(**kw):
            # Simulate a long pause: the same worker identity is restarted and
            # reclaims the expired job before the original invocation returns.
            recovered.append(self.queue.run_one(worker_id='shared-worker', runner=valid_result,
                now=NOW + timedelta(seconds=6), lease_seconds=30,
                experiment_recorder=recorder,
                worker_liveness_verifier=lambda old_worker, old_token: True))
            return valid_result(**kw)

        final = self.queue.run_one(worker_id='shared-worker', runner=stale_runner,
            now=NOW, lease_seconds=5, experiment_recorder=recorder)

        self.assertEqual(final.status, 'SUCCEEDED')
        self.assertEqual(len(recovered), 1)
        self.assertIsNone(recovered[0])  # old worker is still live: no reclaim
        self.assertEqual(self.queue.get('job-fenced').status, 'SUCCEEDED')
        self.assertEqual(recorder.verify_family_inventory_parity("momentum"), 1)
        actions = [event['action'] for event in self.queue.events('job-fenced')]
        self.assertEqual(actions, ['ENQUEUED', 'CLAIMED', 'SUCCEEDED'])

    def test_expired_lease_without_liveness_authority_is_not_reclaimed(self):
        self.queue.enqueue(job_id='job-no-authority', candidate_id='alg-no-authority',
            dataset=self.manifest(), config={'x': 1}, seed=1, created_at=NOW)
        with self.queue._db() as db:
            db.execute("UPDATE research_jobs SET status='RUNNING',worker_id='possibly-live',lease_until=?,lease_token=? WHERE job_id=?",
                ((NOW - timedelta(seconds=1)).isoformat(), "opaque-token", "job-no-authority"))
        called = []
        result = self.queue.run_one(worker_id='replacement', runner=lambda **_: called.append(True) or {},
            now=NOW)
        self.assertIsNone(result)
        self.assertEqual(called, [])
        self.assertEqual(self.queue.get('job-no-authority').status, 'RUNNING')

    def test_expired_lease_liveness_verifier_must_return_literal_false(self):
        self.queue.enqueue(job_id='job-live', candidate_id='alg-live',
            dataset=self.manifest(), config={'x': 1}, seed=1, created_at=NOW)
        with self.queue._db() as db:
            db.execute("UPDATE research_jobs SET status='RUNNING',worker_id='live-worker',lease_until=?,lease_token=? WHERE job_id=?",
                ((NOW - timedelta(seconds=1)).isoformat(), "live-token", "job-live"))
        called = []
        result = self.queue.run_one(worker_id='replacement', runner=lambda **_: called.append(True) or {},
            now=NOW,
            worker_liveness_verifier=lambda worker, token: None)
        self.assertIsNone(result)
        self.assertEqual(called, [])
        self.assertEqual(self.queue.get('job-live').status, 'RUNNING')

    def test_dataset_licenses_requiring_legal_review_are_blocked(self):
        for license_id in ("CC-BY-SA-4.0", "CC-BY-NC-4.0"):
            with self.subTest(license_id=license_id):
                with self.assertRaises(PermissionError):
                    self.queue.enqueue(job_id="blocked-" + license_id, candidate_id="alg",
                        dataset=self.manifest(license_id=license_id), config={"x": 1},
                        seed=1, created_at=NOW)

    def test_unknown_dataset_license_is_blocked(self):
        with self.assertRaises(PermissionError):
            self.queue.enqueue(job_id='bad-license', candidate_id='alg', dataset=self.manifest(license_id='UNKNOWN'),
                config={'x': 1}, seed=1, created_at=NOW)

if __name__ == '__main__': unittest.main()

from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from qiyun.algorithm_research import AlgorithmResearchRegistry

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
H = 'a' * 64
CHECKS = {
    'out_of_sample': True, 'walk_forward': True, 'cost_stress': True,
    'drawdown_stress': True, 'no_lookahead': True, 'no_survivorship_bias': True,
    'no_data_leakage': True, 'multiple_testing_control': True, 'reproducible': True,
}

class AlgorithmResearchRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry = AlgorithmResearchRegistry(Path(self.tmp.name) / 'research.sqlite3', evidence_verifier=lambda manifest_json, manifest_sha256: True, release_artifact_verifier=lambda candidate_id, release_id, artifact_sha256: True)
        self.registry.register(candidate_id='alg-1', name='Cross-sectional momentum', family='momentum',
            source_uri='https://example.org/paper', source_license='MIT', discovered_by='researcher', discovered_at=NOW)

    def tearDown(self): self.tmp.cleanup()

    def _manifest(self, report, experiment_id='exp-time', checks=CHECKS):
        checks_json = json.dumps(dict(checks), sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
        return {'candidate_id': 'alg-1', 'experiment_id': experiment_id,
            'code_sha256': H, 'dataset_sha256': 'b'*64,
            'config_sha256': 'c'*64, 'report_sha256': report,
            'checks_sha256': sha256(checks_json.encode('utf-8')).hexdigest(),
            'multiple_testing_report_sha256': 'f'*64,
            'multiple_testing_method_version': 'cscv-pbo-v1'}

    def _prepare_validation(self):
        self.registry.record_implementation('alg-1', code_sha256=H,
            implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-time', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64,
            result={}, created_by='runner', created_at=NOW)
        self.registry.record_validation('alg-1', validation_id='val-time', report_sha256='d'*64,
            checks=CHECKS, evidence_manifest=self._manifest('d'*64), validated_by='validator', validated_at=NOW)

    def test_implementation_cannot_precede_candidate_discovery(self):
        with self.assertRaisesRegex(ValueError, "实现时间不得早于"):
            self.registry.record_implementation('alg-1', code_sha256=H,
                implementer_id='engineer', implemented_at=NOW-timedelta(seconds=1))
        self.assertEqual(self.registry.get('alg-1').state, 'DISCOVERED')

    def test_experiment_cannot_precede_implementation(self):
        self.registry.record_implementation('alg-1', code_sha256=H,
            implementer_id='engineer', implemented_at=NOW)
        with self.assertRaisesRegex(ValueError, "实验时间不得早于"):
            self.registry.record_experiment('alg-1', experiment_id='exp-early', dataset_sha256='b'*64,
                dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64,
                result={}, created_by='runner', created_at=NOW-timedelta(seconds=1))
        self.assertEqual(self.registry.get('alg-1').state, 'IMPLEMENTED')

    def test_new_experiment_cannot_precede_existing_experiment(self):
        self.registry.record_implementation('alg-1', code_sha256=H,
            implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-first', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64,
            result={}, created_by='runner', created_at=NOW)
        with self.assertRaisesRegex(ValueError, "新实验时间不得早于既有实验"):
            self.registry.record_experiment('alg-1', experiment_id='exp-backdated', dataset_sha256='b'*64,
                dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64,
                result={}, created_by='runner', created_at=NOW-timedelta(seconds=1))
        self.assertEqual(self.registry.get('alg-1').latest_experiment_id, 'exp-first')

    def test_validation_cannot_precede_latest_experiment(self):
        self.registry.record_implementation('alg-1', code_sha256=H,
            implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-time', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64,
            result={}, created_by='runner', created_at=NOW)
        with self.assertRaisesRegex(ValueError, "验证时间不得早于"):
            self.registry.record_validation('alg-1', validation_id='val-time', report_sha256='d'*64,
                checks=CHECKS, evidence_manifest=self._manifest('d'*64), validated_by='validator', validated_at=NOW-timedelta(seconds=1))
        self.assertEqual(self.registry.get('alg-1').state, 'EXPERIMENTED')

    def test_approval_cannot_precede_validation(self):
        self._prepare_validation()
        with self.assertRaisesRegex(ValueError, "批准时间不得早于"):
            self.registry.approve('alg-1', approver_id='owner', rationale='reviewed',
                approved_at=NOW-timedelta(seconds=1))
        self.assertEqual(self.registry.get('alg-1').state, 'VALIDATED')

    def test_release_candidate_cannot_precede_approval(self):
        self._prepare_validation()
        self.registry.approve('alg-1', approver_id='owner', rationale='reviewed', approved_at=NOW)
        with self.assertRaisesRegex(ValueError, "打包时间不得早于"):
            self.registry.mark_release_candidate('alg-1', release_id='rc-time',
                artifact_sha256='e'*64, actor_id='release-manager',
                created_at=NOW-timedelta(seconds=1))
        self.assertEqual(self.registry.get('alg-1').state, 'APPROVED')

    def test_implementer_cannot_approve_own_candidate(self):
        self._prepare_validation()
        with self.assertRaisesRegex(PermissionError, "研究参与者不得批准"):
            self.registry.approve('alg-1', approver_id='engineer', rationale='self approval',
                approved_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'VALIDATED')

    def test_experiment_runner_cannot_approve_candidate(self):
        self._prepare_validation()
        with self.assertRaisesRegex(PermissionError, "研究参与者不得批准"):
            self.registry.approve('alg-1', approver_id='runner', rationale='self approval',
                approved_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'VALIDATED')

    def test_full_lifecycle_requires_independent_human_approval_and_never_executable(self):
        r = self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        self.assertEqual(r.state, 'IMPLEMENTED')
        r = self.registry.record_experiment('alg-1', experiment_id='exp-1', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64,
            result={'oos_sharpe': 0.8, 'benchmark': 'equal_weight'}, created_by='runner', created_at=NOW)
        self.assertEqual(r.state, 'EXPERIMENTED')
        r = self.registry.record_validation('alg-1', validation_id='val-1', report_sha256='d'*64,
            checks=CHECKS, evidence_manifest=self._manifest('d'*64, 'exp-1'), validated_by='validator', validated_at=NOW)
        self.assertEqual(r.state, 'VALIDATED')
        with self.assertRaises(PermissionError):
            self.registry.approve('alg-1', approver_id='validator', rationale='self approval', approved_at=NOW)
        r = self.registry.approve('alg-1', approver_id='owner', rationale='reviewed evidence', approved_at=NOW)
        self.assertEqual(r.state, 'APPROVED')
        r = self.registry.mark_release_candidate('alg-1', release_id='rc-1', artifact_sha256='e'*64,
            actor_id='release-manager', created_at=NOW)
        self.assertEqual(r.state, 'RELEASE_CANDIDATE')
        self.assertFalse(r.executable)
        self.assertEqual([e['to_state'] for e in self.registry.list_events('alg-1')],
            ['DISCOVERED', 'IMPLEMENTED', 'EXPERIMENTED', 'VALIDATED', 'APPROVED', 'RELEASE_CANDIDATE'])

    def test_implementation_is_blocked_when_source_license_does_not_allow_derivatives(self):
        self.registry.register(candidate_id='unknown-license', name='Unknown license model', family='factor',
            source_uri='https://example.org/unknown', source_license='UNKNOWN', discovered_by='researcher', discovered_at=NOW)
        with self.assertRaises(PermissionError):
            self.registry.record_implementation('unknown-license', code_sha256=H,
                implementer_id='engineer', implemented_at=NOW)
        self.assertEqual(self.registry.get('unknown-license').state, 'DISCOVERED')

    def test_research_only_source_cannot_bypass_implementation_license_gate(self):
        self.registry.register(candidate_id='research-only', name='Research only model', family='factor',
            source_uri='https://example.org/research-only', source_license='research-only',
            discovered_by='researcher', discovered_at=NOW)
        with self.assertRaises(PermissionError):
            self.registry.record_implementation('research-only', code_sha256=H,
                implementer_id='engineer', implemented_at=NOW)
        self.assertEqual(self.registry.get('research-only').state, 'DISCOVERED')

    def test_validation_rejects_missing_bias_controls(self):
        self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-1', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64, result={}, created_by='runner', created_at=NOW)
        bad = dict(CHECKS); bad['no_data_leakage'] = False
        with self.assertRaises(ValueError):
            self.registry.record_validation('alg-1', validation_id='val-1', report_sha256='d'*64,
                checks=bad, evidence_manifest=self._manifest('d'*64), validated_by='validator', validated_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'EXPERIMENTED')

    def test_experiment_rejects_future_data_cutoff(self):
        self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        with self.assertRaises(ValueError):
            self.registry.record_experiment('alg-1', experiment_id='exp-future', dataset_sha256='b'*64,
                dataset_cutoff=NOW+timedelta(seconds=1), config_sha256='c'*64, result={}, created_by='runner', created_at=NOW)

    def test_candidate_id_conflict_rejected(self):
        with self.assertRaises(ValueError):
            self.registry.register(candidate_id='alg-1', name='Different', family='momentum',
                source_uri='https://example.org/paper', source_license='research-only', discovered_by='researcher', discovered_at=NOW)

    def test_source_and_hash_validation(self):
        with self.assertRaises(ValueError):
            self.registry.register(candidate_id='bad', name='x', family='x', source_uri='http://insecure',
                source_license='unknown', discovered_by='r', discovered_at=NOW)
        with self.assertRaises(ValueError):
            self.registry.record_implementation('alg-1', code_sha256='not-a-hash', implementer_id='e', implemented_at=NOW)


    def test_validation_fails_closed_without_independent_verifier(self):
        registry = AlgorithmResearchRegistry(Path(self.tmp.name) / 'no-verifier.sqlite3')
        registry.register(candidate_id='no-verifier', name='No verifier', family='factor',
            source_uri='https://example.org/paper', source_license='MIT', discovered_by='researcher', discovered_at=NOW)
        registry.record_implementation('no-verifier', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        registry.record_experiment('no-verifier', experiment_id='exp-no-verifier', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64, result={}, created_by='runner', created_at=NOW)
        checks_json = json.dumps(CHECKS, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
        manifest = {'candidate_id': 'no-verifier', 'experiment_id': 'exp-no-verifier', 'code_sha256': H,
            'dataset_sha256': 'b'*64, 'config_sha256': 'c'*64, 'report_sha256': 'd'*64,
            'checks_sha256': sha256(checks_json.encode('utf-8')).hexdigest(),
            'multiple_testing_report_sha256': 'f'*64,
            'multiple_testing_method_version': 'cscv-pbo-v1'}
        with self.assertRaisesRegex(PermissionError, '独立证据验证器'):
            registry.record_validation('no-verifier', validation_id='val-no-verifier', report_sha256='d'*64,
                checks=CHECKS, evidence_manifest=manifest, validated_by='validator', validated_at=NOW)
        self.assertEqual(registry.get('no-verifier').state, 'EXPERIMENTED')

    def test_validation_requires_versioned_multiple_testing_evidence(self):
        self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-time', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64, result={}, created_by='runner', created_at=NOW)
        missing = self._manifest('d'*64)
        del missing['multiple_testing_report_sha256']
        with self.assertRaisesRegex(ValueError, '字段必须完整'):
            self.registry.record_validation('alg-1', validation_id='val-no-pbo', report_sha256='d'*64,
                checks=CHECKS, evidence_manifest=missing, validated_by='validator', validated_at=NOW)
        unsupported = self._manifest('d'*64)
        unsupported['multiple_testing_method_version'] = 'unknown-method'
        with self.assertRaisesRegex(ValueError, '方法版本不受支持'):
            self.registry.record_validation('alg-1', validation_id='val-bad-pbo-version', report_sha256='d'*64,
                checks=CHECKS, evidence_manifest=unsupported, validated_by='validator', validated_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'EXPERIMENTED')

    def test_validation_rejects_manifest_not_bound_to_latest_experiment(self):
        self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-time', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64, result={}, created_by='runner', created_at=NOW)
        manifest = self._manifest('d'*64, 'different-experiment')
        with self.assertRaisesRegex(ValueError, '证据清单与候选代码'):
            self.registry.record_validation('alg-1', validation_id='val-mismatch', report_sha256='d'*64,
                checks=CHECKS, evidence_manifest=manifest, validated_by='validator', validated_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'EXPERIMENTED')

    def test_validation_rejects_manifest_with_different_gate_results(self):
        self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)
        self.registry.record_experiment('alg-1', experiment_id='exp-time', dataset_sha256='b'*64,
            dataset_cutoff=NOW-timedelta(days=1), config_sha256='c'*64, result={}, created_by='runner', created_at=NOW)
        altered = dict(CHECKS)
        altered['no_lookahead'] = False
        with self.assertRaisesRegex(ValueError, '未绑定本次完整验证门槛结果'):
            self.registry.record_validation('alg-1', validation_id='val-mismatch-checks', report_sha256='d'*64,
                checks=CHECKS, evidence_manifest=self._manifest('d'*64, checks=altered),
                validated_by='validator', validated_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'EXPERIMENTED')

    def test_approval_rechecks_external_evidence_instead_of_trusting_stored_verified_flag(self):
        calls = {'count': 0}
        def verifier(manifest_json, manifest_sha256):
            calls['count'] += 1
            return calls['count'] == 1
        self.registry.evidence_verifier = verifier
        self._prepare_validation()
        with self.assertRaisesRegex(PermissionError, '批准时独立证据复核未通过'):
            self.registry.approve('alg-1', approver_id='owner', rationale='reviewed', approved_at=NOW)
        self.assertEqual(calls['count'], 2)
        self.assertEqual(self.registry.get('alg-1').state, 'VALIDATED')

    def test_release_candidate_fails_closed_without_independent_artifact_verifier(self):
        self._prepare_validation()
        self.registry.approve('alg-1', approver_id='owner', rationale='reviewed', approved_at=NOW)
        self.registry.release_artifact_verifier = None
        with self.assertRaisesRegex(PermissionError, '缺少独立发布制品验证器'):
            self.registry.mark_release_candidate('alg-1', release_id='rc-unverified',
                artifact_sha256='e'*64, actor_id='release-manager', created_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'APPROVED')

    def test_release_candidate_rejects_false_or_raising_artifact_verifier(self):
        self._prepare_validation()
        self.registry.approve('alg-1', approver_id='owner', rationale='reviewed', approved_at=NOW)
        self.registry.release_artifact_verifier = lambda candidate_id, release_id, artifact_sha256: False
        with self.assertRaisesRegex(PermissionError, '独立验证未通过'):
            self.registry.mark_release_candidate('alg-1', release_id='rc-rejected',
                artifact_sha256='e'*64, actor_id='release-manager', created_at=NOW)
        def broken_verifier(candidate_id, release_id, artifact_sha256):
            raise RuntimeError('verifier unavailable')
        self.registry.release_artifact_verifier = broken_verifier
        with self.assertRaisesRegex(PermissionError, '独立验证异常'):
            self.registry.mark_release_candidate('alg-1', release_id='rc-error',
                artifact_sha256='e'*64, actor_id='release-manager', created_at=NOW)
        self.assertEqual(self.registry.get('alg-1').state, 'APPROVED')

    def test_retired_candidate_cannot_be_approved(self):
        self.registry.retire('alg-1', actor_id='owner', reason='license incompatible', at=NOW)
        with self.assertRaises(ValueError):
            self.registry.record_implementation('alg-1', code_sha256=H, implementer_id='engineer', implemented_at=NOW)


    def test_suspend_rejects_timestamp_earlier_than_latest_lifecycle_change(self):
        self.registry.suspend('alg-1', actor_id='risk-owner', reason='review hold',
                              at=NOW + timedelta(seconds=10))
        before_events = self.registry.list_events('alg-1')
        with self.assertRaisesRegex(ValueError, '不得早于候选最近一次生命周期变更时间'):
            self.registry.suspend('alg-1', actor_id='risk-owner', reason='backdated hold',
                                  at=NOW + timedelta(seconds=5))
        candidate = self.registry.get('alg-1')
        self.assertEqual(candidate.state, 'SUSPENDED')
        self.assertEqual(candidate.updated_at, (NOW + timedelta(seconds=10)).isoformat())
        self.assertEqual(len(self.registry.list_events('alg-1')), len(before_events))

    def test_retirement_cannot_backdate_over_prior_suspension(self):
        self.registry.suspend('alg-1', actor_id='risk-owner', reason='review hold',
                              at=NOW + timedelta(seconds=10))
        with self.assertRaisesRegex(ValueError, '不得早于候选最近一次生命周期变更时间'):
            self.registry.retire('alg-1', actor_id='risk-owner', reason='retire',
                                 at=NOW + timedelta(seconds=9))
        self.assertEqual(self.registry.get('alg-1').state, 'SUSPENDED')

if __name__ == '__main__': unittest.main()

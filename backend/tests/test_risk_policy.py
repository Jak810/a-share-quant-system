import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone

from qiyun.models import AuthorizationStage
from qiyun.risk_policy import load_risk_policy

ROOT = Path(__file__).resolve().parents[2]


class RiskPolicyTests(unittest.TestCase):
    def test_repository_policy_is_draft_and_flags_unapproved_parameters(self):
        policy = load_risk_policy(ROOT / "config" / "risk.json", stage=AuthorizationStage.PAPER)
        self.assertEqual(policy.status, "draft")
        self.assertEqual(policy.config.risk_per_trade, 0.02)
        self.assertEqual(set(policy.unapproved_parameters), {"max_daily_loss", "max_drawdown", "max_stop_distance"})
        self.assertFalse(policy.fully_approved)

    def test_draft_is_rejected_for_live_stages(self):
        for stage in (AuthorizationStage.MANUAL_LIVE, AuthorizationStage.GUARDED_AUTO):
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                load_risk_policy(ROOT / "config" / "risk.json", stage=stage)

    def test_missing_parameter_fails_closed(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        del raw["parameters"]["max_drawdown"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                load_risk_policy(path, stage=AuthorizationStage.PAPER)

    def test_unhashable_policy_and_parameter_states_are_rejected_cleanly(self):
        for mutate in (
            lambda raw: raw.update(status=[]),
            lambda raw: raw["parameters"]["risk_per_trade"].update(approval_status=[]),
        ):
            raw = json.loads((ROOT / "config" / "risk.json").read_text())
            mutate(raw)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "risk.json"
                path.write_text(json.dumps(raw))
                with self.assertRaises(ValueError):
                    load_risk_policy(path, stage=AuthorizationStage.PAPER)

    def test_unknown_parameter_fails_closed(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        raw["parameters"]["mystery"] = {"value": 1, "approval_status": "approved"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                load_risk_policy(path, stage=AuthorizationStage.PAPER)

    def test_approved_policy_requires_all_parameter_approvals(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        raw["status"] = "approved"
        raw["effective_from"] = "2026-01-01T00:00:00Z"
        raw["approval"] = {"approved_by": "reviewer", "approved_at": "2026-01-01T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                load_risk_policy(path, stage=AuthorizationStage.PAPER,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def test_approved_policy_requires_timezone_aware_timestamps(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        for item in raw["parameters"].values():
            item["approval_status"] = "approved"
        raw["status"] = "approved"
        raw["effective_from"] = "2026-01-01T00:00:00"
        raw["approval"] = {"approved_by": "reviewer", "approved_at": "2026-01-01T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                load_risk_policy(path, stage=AuthorizationStage.PAPER,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def test_fully_approved_policy_requires_complete_metadata(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        for item in raw["parameters"].values():
            item["approval_status"] = "approved"
        raw["status"] = "approved"
        raw["effective_from"] = "2026-01-01T00:00:00Z"
        raw["approval"] = {"approved_by": "authorized-reviewer", "approved_at": "2025-12-31T12:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            policy = load_risk_policy(path, stage=AuthorizationStage.PAPER,
                                      now=datetime(2026, 12, 21, tzinfo=timezone.utc))
        self.assertTrue(policy.fully_approved)
        self.assertEqual(policy.unapproved_parameters, ())

    def test_future_effective_policy_is_rejected(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        for item in raw["parameters"].values():
            item["approval_status"] = "approved"
        raw["status"] = "approved"
        raw["effective_from"] = "2027-01-01T00:00:00Z"
        raw["approval"] = {"approved_by": "reviewer", "approved_at": "2026-12-20T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                load_risk_policy(path, stage=AuthorizationStage.PAPER,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def test_duplicate_json_keys_are_rejected(self):
        content = (ROOT / "config" / "risk.json").read_text()
        content = content.replace('"schema_version": 1,', '"schema_version": 1,\n  "schema_version": 1,', 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(content)
            with self.assertRaisesRegex(ValueError, "重复字段"):
                load_risk_policy(path, stage=AuthorizationStage.PAPER)

    def test_unknown_root_field_is_rejected(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        raw["runtime_override"] = True
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "未知顶层字段"):
                load_risk_policy(path, stage=AuthorizationStage.PAPER)

    def test_approved_policy_cannot_have_future_approval_timestamp(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        for item in raw["parameters"].values():
            item["approval_status"] = "approved"
        raw["status"] = "approved"
        raw["effective_from"] = "2026-01-01T00:00:00Z"
        raw["approval"] = {"approved_by": "reviewer", "approved_at": "2026-12-22T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "审批时间不得晚于当前时间"):
                load_risk_policy(path, stage=AuthorizationStage.PAPER,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def test_approved_policy_cannot_be_effective_before_approval(self):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        for item in raw["parameters"].values():
            item["approval_status"] = "approved"
        raw["status"] = "approved"
        raw["effective_from"] = "2026-01-01T00:00:00Z"
        raw["approval"] = {"approved_by": "reviewer", "approved_at": "2026-01-02T00:00:00Z"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "审批时间不得晚于生效时间"):
                load_risk_policy(path, stage=AuthorizationStage.PAPER,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def _write_fully_approved_policy(self, directory):
        raw = json.loads((ROOT / "config" / "risk.json").read_text())
        for item in raw["parameters"].values():
            item["approval_status"] = "approved"
        raw["status"] = "approved"
        raw["effective_from"] = "2026-01-01T00:00:00Z"
        raw["approval"] = {
            "approved_by": "claimed-reviewer",
            "approved_at": "2025-12-31T12:00:00Z",
            "approval_reference": "unsigned-reference",
        }
        path = Path(directory) / "risk.json"
        path.write_text(json.dumps(raw))
        return path

    def test_manual_live_rejects_plaintext_approval_without_external_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_fully_approved_policy(tmp)
            with self.assertRaisesRegex(ValueError, "外部可信审批"):
                load_risk_policy(path, stage=AuthorizationStage.MANUAL_LIVE,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def test_manual_live_requires_verifier_to_return_literal_true(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_fully_approved_policy(tmp)
            for verifier in (lambda snapshot: False, lambda snapshot: 1, lambda snapshot: "true"):
                with self.subTest(verifier=verifier), self.assertRaisesRegex(ValueError, "外部审批签名"):
                    load_risk_policy(path, stage=AuthorizationStage.MANUAL_LIVE,
                                     now=datetime(2026, 12, 21, tzinfo=timezone.utc),
                                     approval_verifier=verifier)

    def test_manual_live_accepts_policy_only_after_external_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_fully_approved_policy(tmp)
            seen = []
            policy = load_risk_policy(
                path, stage=AuthorizationStage.MANUAL_LIVE,
                now=datetime(2026, 12, 21, tzinfo=timezone.utc),
                approval_verifier=lambda snapshot: seen.append(snapshot.content_sha256) is None,
            )
        self.assertTrue(policy.fully_approved)
        self.assertEqual(seen, [policy.content_sha256])

    def test_guarded_auto_is_disabled_even_with_approved_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_fully_approved_policy(tmp)
            with self.assertRaisesRegex(ValueError, "GUARDED_AUTO"):
                load_risk_policy(path, stage=AuthorizationStage.GUARDED_AUTO,
                                 now=datetime(2026, 12, 21, tzinfo=timezone.utc),
                                 approval_verifier=lambda snapshot: True)

    def test_manual_live_requires_external_approval_evidence_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_fully_approved_policy(tmp)
            raw = json.loads(path.read_text())
            raw["approval"]["approval_reference"] = " "
            path.write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "缺少外部审批证据引用"):
                load_risk_policy(
                    path, stage=AuthorizationStage.MANUAL_LIVE,
                    now=datetime(2026, 12, 21, tzinfo=timezone.utc),
                    approval_verifier=lambda snapshot: True,
                )


if __name__ == "__main__":
    unittest.main()

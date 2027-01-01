import unittest
from datetime import date, datetime, timedelta, timezone
from qiyun.data_ingest import OHLCVBar, DataBatch
from qiyun.dataset_provenance import SignedDatasetManifest
from qiyun.universe import SecurityMasterRecord, SecurityAttributePeriod, ScanConfig
from qiyun.candidate_grade_universe import scan_candidate_grade_universe, security_master_snapshot_sha256

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 1, 25, 15, 0, tzinfo=TZ)

def fixture():
    start = datetime(2026, 1, 1, 15, 0, tzinfo=TZ)
    bars = []
    for i in range(25):
        close = 10 * (1 + 0.002 * i)
        bars.append(OHLCVBar("000001.SZ", start + timedelta(days=i), close,
            close * 1.01, close * 0.99, close, 1_000_000, 50_000_000,
            "trusted-fixture", "raw", False, False, False))
    batch = DataBatch(tuple(bars), "trusted-fixture", "a" * 64, len(bars), "raw")
    master = (SecurityMasterRecord("000001.SZ", "sample", "SZSE", "MAIN", "software",
        date(2020, 1, 1), active=True),)
    attrs = (SecurityAttributePeriod("000001.SZ", date(2020, 1, 1), None,
        "MAIN", "software", False, False, "provider-a", "b" * 64),)
    return batch, master, attrs

def manifest_for(digest, *, signature="valid-signature", available=NOW):
    return SignedDatasetManifest(provider_id="provider-a", dataset_id="cn-ashare-security-master-v1",
        snapshot_id="snapshot-1", dataset_sha256=digest, schema_sha256="c" * 64,
        retrieved_at=NOW + timedelta(days=1), available_through=available,
        signer_key_id="key-1", signature=signature)

class CandidateGradeUniverseTests(unittest.TestCase):
    def test_signed_snapshot_is_bound_and_deterministic(self):
        batch, master, attrs = fixture()
        digest = security_master_snapshot_sha256(master, attrs)
        args = dict(manifest=manifest_for(digest),
            verifier=lambda key, payload, signature: key == "key-1" and signature == "valid-signature",
            allowed_providers=frozenset({"provider-a"}),
            expected_dataset_id="cn-ashare-security-master-v1", config=ScanConfig(min_average_amount=1))
        first = scan_candidate_grade_universe(batch, master, attrs, **args)
        second = scan_candidate_grade_universe(batch, tuple(reversed(master)), tuple(reversed(attrs)), **args)
        self.assertEqual(first.snapshot_sha256, second.snapshot_sha256)
        self.assertEqual(first.report.candidates, second.report.candidates)
        self.assertEqual(first.status, "VERIFIED_INPUT_PROVENANCE")

    def test_bad_signature_untrusted_provider_and_tampering_fail_closed(self):
        batch, master, attrs = fixture()
        digest = security_master_snapshot_sha256(master, attrs)
        cases = (
            (manifest_for(digest, signature="bad"), frozenset({"provider-a"}), lambda *_: False),
            (manifest_for(digest), frozenset({"other-provider"}), lambda *_: True),
            (manifest_for("d" * 64), frozenset({"provider-a"}), lambda *_: True),
        )
        for signed, providers, verifier in cases:
            with self.subTest(providers=providers), self.assertRaises(PermissionError):
                scan_candidate_grade_universe(batch, master, attrs, manifest=signed,
                    verifier=verifier, allowed_providers=providers,
                    expected_dataset_id="cn-ashare-security-master-v1",
                    config=ScanConfig(min_average_amount=1))

    def test_future_available_through_and_missing_history_fail_closed(self):
        batch, master, attrs = fixture()
        digest = security_master_snapshot_sha256(master, attrs)
        with self.assertRaises(PermissionError):
            scan_candidate_grade_universe(batch, master, attrs,
                manifest=manifest_for(digest, available=NOW + timedelta(days=1)),
                verifier=lambda *_: True, allowed_providers=frozenset({"provider-a"}),
                expected_dataset_id="cn-ashare-security-master-v1", config=ScanConfig(min_average_amount=1))
        empty_digest = security_master_snapshot_sha256(master, ())
        with self.assertRaises(PermissionError):
            scan_candidate_grade_universe(batch, master, (),
                manifest=manifest_for(empty_digest), verifier=lambda *_: True,
                allowed_providers=frozenset({"provider-a"}),
                expected_dataset_id="cn-ashare-security-master-v1", config=ScanConfig(min_average_amount=1))

    def test_overlapping_attribute_periods_are_rejected(self):
        batch, master, attrs = fixture()
        overlap = attrs + (SecurityAttributePeriod("000001.SZ", date(2026, 1, 10), None,
            "MAIN", "other", True, False, "provider-a", "d" * 64),)
        digest = security_master_snapshot_sha256(master, overlap)
        with self.assertRaises(ValueError):
            scan_candidate_grade_universe(batch, master, overlap, manifest=manifest_for(digest),
                verifier=lambda *_: True, allowed_providers=frozenset({"provider-a"}),
                expected_dataset_id="cn-ashare-security-master-v1", config=ScanConfig(min_average_amount=1))

if __name__ == "__main__":
    unittest.main()

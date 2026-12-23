import hashlib
import unittest
from datetime import datetime, timedelta, timezone

from qiyun.dataset_provenance import SignedDatasetManifest

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
DATA = "a" * 64
SCHEMA = "b" * 64


def manifest(**changes):
    values = dict(provider_id="licensed-vendor", dataset_id="daily-bars",
                  snapshot_id="snapshot-20261223", dataset_sha256=DATA,
                  schema_sha256=SCHEMA, retrieved_at=NOW,
                  available_through=NOW - timedelta(days=1),
                  signer_key_id="vendor-key-01", signature="signature")
    values.update(changes)
    return SignedDatasetManifest(**values)


def verifier(key_id, payload, signature):
    return key_id == "vendor-key-01" and signature == hashlib.sha256(payload).hexdigest()


class SignedDatasetManifestTests(unittest.TestCase):
    def signed(self):
        unsigned = manifest(signature="placeholder")
        return manifest(signature=hashlib.sha256(unsigned.signed_payload()).hexdigest())

    def test_valid_signed_manifest_is_accepted(self):
        item = self.signed()
        self.assertTrue(item.verify(verifier, expected_dataset_sha256=DATA,
                                    as_of=NOW, allowed_providers=frozenset({"licensed-vendor"})))

    def test_rejects_untrusted_provider_wrong_hash_and_future_data(self):
        item = self.signed()
        self.assertFalse(item.verify(verifier, expected_dataset_sha256=DATA, as_of=NOW,
                                     allowed_providers=frozenset({"other-vendor"})))
        self.assertFalse(item.verify(verifier, expected_dataset_sha256="c" * 64, as_of=NOW,
                                     allowed_providers=frozenset({"licensed-vendor"})))
        future = self.signed()
        future = manifest(available_through=NOW + timedelta(seconds=1),
                          signature=hashlib.sha256(manifest(available_through=NOW + timedelta(seconds=1)).signed_payload()).hexdigest())
        self.assertFalse(future.verify(verifier, expected_dataset_sha256=DATA, as_of=NOW,
                                       allowed_providers=frozenset({"licensed-vendor"})))

    def test_rejects_forged_signature_and_non_boolean_verifier_result(self):
        item = self.signed()
        self.assertFalse(item.verify(lambda *_: False, expected_dataset_sha256=DATA,
                                     as_of=NOW, allowed_providers=frozenset({"licensed-vendor"})))
        self.assertFalse(item.verify(lambda *_: 1, expected_dataset_sha256=DATA,
                                     as_of=NOW, allowed_providers=frozenset({"licensed-vendor"})))

    def test_rejects_naive_time_bad_hash_and_future_availability_at_construction(self):
        with self.assertRaises(ValueError):
            manifest(retrieved_at=datetime(2026, 12, 23))
        with self.assertRaises(ValueError):
            manifest(dataset_sha256="bad")
        with self.assertRaises(ValueError):
            manifest(available_through=NOW + timedelta(seconds=1))

    def test_manifest_hash_is_deterministic_and_signature_binds_snapshot(self):
        item = self.signed()
        self.assertEqual(item.manifest_sha256, item.manifest_sha256)
        changed = manifest(snapshot_id="different-snapshot", signature=item.signature)
        self.assertNotEqual(item.manifest_sha256, changed.manifest_sha256)
        self.assertFalse(changed.verify(verifier, expected_dataset_sha256=DATA, as_of=NOW,
                                        allowed_providers=frozenset({"licensed-vendor"})))


if __name__ == "__main__":
    unittest.main()

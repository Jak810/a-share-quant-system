import unittest
from datetime import datetime, timedelta, timezone

from qiyun.backtest import FeeSchedule, HistoricalBar
from qiyun.research_cycle import convert_discovery_to_strategy, run_research_cycle
from qiyun.research_governance import ExperimentFamilyAttestation, candidate_family_digest

from test_research_governance import NOW, _dataset_verifier, candidate


UTC = timezone.utc


def bars():
    closes = [10, 10, 10, 10, 10, 12, 13, 14, 9, 8, 8, 11, 12, 13, 14, 15, 10, 9, 8, 8, 8, 9]
    out = []
    start = datetime(2025, 1, 1, 15, tzinfo=UTC)
    for index, close in enumerate(closes):
        out.append(HistoricalBar("600000", start + timedelta(days=index), close, close, "fixture"))
    return out


class ResearchCycleTests(unittest.TestCase):
    def test_unknown_license_cannot_convert_and_cycle_never_grants_trading(self):
        with self.assertRaises(PermissionError):
            convert_discovery_to_strategy(
                discovery_id="d1", family="trend", source_uri="https://example.test/paper",
                license_id="UNKNOWN",
            )
        items = (candidate("alpha"), candidate("beta", p_value=0.2, oos_sharpe=0.1))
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
        result = run_research_cycle(
            discovery_id="alpha", family="trend",
            source_uri="https://example.test/sma", license_id="MIT",
            bars=bars(), fees=FeeSchedule(0, 0, 0, 0),
            candidate=items[0], family_candidates=items,
            family_attestation=proof,
            family_verifier=lambda **payload: payload["signer_id"] == "test-independent-auditor"
                and payload["signature"] == "signed-test-proof",
            now=NOW,
            dataset_provenance_verifier=_dataset_verifier,
            allowed_dataset_providers=frozenset({"licensed-vendor"}),
        )
        self.assertFalse(result.trading_permission)
        self.assertFalse(result.admitted)
        self.assertFalse(result.paper_trading)
        self.assertFalse(result.converted.trading_permission)
        self.assertTrue(result.ranking)
        self.assertGreaterEqual(result.backtest_trade_count, 0)

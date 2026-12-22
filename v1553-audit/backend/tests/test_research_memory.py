import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from qiyun.research import (
    CandidateInput, FactorEvidence, analyst_review, review_candidate,
    risk_review, scan_opportunities, skeptic_review,
)
from qiyun.memory import ResearchMemory

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)


def evidence(factor="trend", value=0.8, weight=1.0, age=60, batch="batch-1"):
    return FactorEvidence(factor, value, weight, "verified-feed",
                          NOW - timedelta(seconds=age), batch,
                          "由上游标准化因子提供；本模块不自行推断原始行情")


class ResearchTests(unittest.TestCase):
    def candidate(self, **kwargs):
        base = dict(code="600000.SH", as_of=NOW, evidence=(evidence(),),
                    invalidation="收盘价跌破结构止损", data_quality="valid",
                    market_regime="risk_on", already_held=False)
        base.update(kwargs)
        return CandidateInput(**base)

    def test_analyst_uses_weighted_normalized_evidence(self):
        op = analyst_review(self.candidate(evidence=(evidence(value=1), evidence("flow", -1, 1, batch="b2"))))
        self.assertEqual(op.score, 50.0)
        self.assertEqual(len(op.evidence_refs), 2)

    def test_missing_evidence_is_caution(self):
        self.assertEqual(analyst_review(self.candidate(evidence=())).verdict, "caution")

    def test_skeptic_rejects_stale_evidence(self):
        op = skeptic_review(self.candidate(evidence=(evidence(age=90000),)), NOW)
        self.assertEqual(op.verdict, "veto")

    def test_skeptic_rejects_degraded_quality(self):
        op = skeptic_review(self.candidate(data_quality="degraded"), NOW)
        self.assertEqual(op.verdict, "veto")

    def test_risk_agent_vetoes_risk_off(self):
        self.assertEqual(risk_review(self.candidate(market_regime="risk_off")).verdict, "veto")

    def test_risk_agent_vetoes_existing_position(self):
        self.assertEqual(risk_review(self.candidate(already_held=True)).verdict, "veto")

    def test_review_candidate_never_executable(self):
        result = review_candidate(self.candidate(), NOW)
        self.assertFalse(result.executable)
        self.assertEqual(result.status, "research_candidate")

    def test_risk_veto_dominates_high_score(self):
        result = review_candidate(self.candidate(market_regime="risk_off"), NOW)
        self.assertEqual(result.score, 90.0)
        self.assertEqual(result.status, "veto")

    def test_scanner_ranks_candidates_deterministically(self):
        good = self.candidate()
        veto = self.candidate(code="000001.SZ", market_regime="risk_off")
        result = scan_opportunities([veto, good], NOW)
        self.assertEqual([x.code for x in result], ["600000.SH", "000001.SZ"])

    def test_bad_factor_timestamp_rejected(self):
        with self.assertRaises(ValueError):
            FactorEvidence("x", 0, 1, "s", datetime(2026, 1, 1), "b", "r")

    def test_bad_factor_value_rejected(self):
        with self.assertRaises(ValueError):
            evidence(value=1.1)


class MemoryTests(unittest.TestCase):
    def test_append_and_read(self):
        memory = ResearchMemory()
        self.assertTrue(memory.append("e1", NOW, "decision", "600000.SH",
                                      {"score": 72}, ("batch-1",)))
        rows = memory.history("600000.SH")
        self.assertEqual(rows[0]["payload"]["score"], 72)
        memory.close()

    def test_duplicate_event_id_is_idempotent(self):
        memory = ResearchMemory()
        args = ("e1", NOW, "decision", "600000.SH", {"score": 72}, ("batch-1",))
        self.assertTrue(memory.append(*args))
        self.assertFalse(memory.append(*args))
        self.assertEqual(len(memory.history("600000.SH")), 1)
        memory.close()

    def test_memory_requires_source_refs(self):
        memory = ResearchMemory()
        with self.assertRaises(ValueError):
            memory.append("e1", NOW, "decision", "600000.SH", {}, ())
        memory.close()

    def test_memory_rejects_naive_time(self):
        memory = ResearchMemory()
        with self.assertRaises(ValueError):
            memory.append("e1", datetime(2026, 1, 1), "decision", "600000.SH", {}, ("b",))
        memory.close()

    def test_memory_persists_to_sqlite_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.db"
            first = ResearchMemory(db)
            first.append("e1", NOW, "decision", "600000.SH", {"status": "observe"}, ("b",))
            first.close()
            second = ResearchMemory(db)
            self.assertEqual(len(second.history("600000.SH")), 1)
            second.close()

    def test_memory_rejects_nan_payload(self):
        memory = ResearchMemory()
        with self.assertRaises(ValueError):
            memory.append("e1", NOW, "decision", "600000.SH", {"bad": float("nan")}, ("b",))
        memory.close()


if __name__ == "__main__":
    unittest.main()

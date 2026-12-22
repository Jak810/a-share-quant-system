from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import unittest
from qiyun.news_event_registry import GlobalNewsEventRegistry

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)

class NewsEventRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.r = GlobalNewsEventRegistry(Path(self.tmp.name) / 'news.sqlite3')
        self.r.register_source(source_id='official-cn', domain='gov.cn', region='CN', trust_tier='OFFICIAL',
            license_policy='public-notice-metadata', enabled=True, registered_at=NOW)
        self.r.register_source(source_id='media-1', domain='news.example', region='GLOBAL', trust_tier='VERIFIED_MEDIA',
            license_policy='metadata-only', enabled=True, registered_at=NOW)

    def tearDown(self): self.tmp.cleanup()

    def article(self, source='official-cn', ext='n1', digest='a'*64, pub=NOW-timedelta(minutes=5), got=NOW-timedelta(minutes=4)):
        return self.r.ingest_article(source_id=source, external_id=ext, url='https://example.org/story/'+ext,
            title='Policy update', language='zh-CN', published_at=pub, retrieved_at=got, content_sha256=digest)

    def test_same_story_from_multiple_sources_is_clustered_not_counted_as_new_story(self):
        a = self.article()
        b = self.article(source='media-1', ext='copy-1')
        self.assertEqual(a.story_id, b.story_id)
        self.assertEqual(self.r.story_sources(a.story_id), ('media-1', 'official-cn'))

    def test_event_available_only_after_all_evidence_retrieved(self):
        a = self.article()
        event = self.r.record_event(event_id='event-1', event_type='REGULATION', direction=-1,
            impact_strength=0.8, confidence=0.9, novelty=0.7, uncertainty=0.2, a_share_relevance=0.95,
            evidence_article_ids=[a.article_id], affected_instruments=['510300.SH'], analyst_id='analyst', analyzed_at=NOW)
        self.assertFalse(event.executable)
        self.assertEqual(self.r.events_as_of(NOW-timedelta(minutes=5)), ())
        self.assertEqual(len(self.r.events_as_of(NOW)), 1)

    def test_event_confidence_cannot_exceed_evidence_source_trust_ceiling(self):
        article = self.article(source='media-1', ext='trust-cap')
        with self.assertRaisesRegex(ValueError, "置信度超过"):
            self.r.record_event(event_id='overconfident', event_type='REGULATION', direction=1,
                impact_strength=0.7, confidence=0.81, novelty=0.7, uncertainty=0.2,
                a_share_relevance=0.8, evidence_article_ids=[article.article_id],
                affected_instruments=[], analyst_id='analyst', analyzed_at=NOW)

    def test_rejects_future_publication_timestamp(self):
        with self.assertRaises(ValueError):
            self.article(pub=NOW+timedelta(minutes=1), got=NOW)

    def test_rejects_disabled_or_unknown_source(self):
        with self.assertRaises(PermissionError):
            self.r.ingest_article(source_id='missing', external_id='x', url='https://example.org/x', title='x',
                language='en', published_at=NOW-timedelta(minutes=1), retrieved_at=NOW, content_sha256='b'*64)

    def test_article_idempotency_and_conflict(self):
        a = self.article()
        b = self.article()
        self.assertEqual(a.article_id, b.article_id)
        with self.assertRaises(ValueError):
            self.article(digest='c'*64)

    def test_event_requires_evidence_and_no_analysis_before_retrieval(self):
        a = self.article(got=NOW-timedelta(minutes=1))
        with self.assertRaises(ValueError):
            self.r.record_event(event_id='bad', event_type='POLICY', direction=1, impact_strength=.5,
                confidence=.5, novelty=.5, uncertainty=.5, a_share_relevance=.5,
                evidence_article_ids=[a.article_id], affected_instruments=[], analyst_id='a',
                analyzed_at=NOW-timedelta(minutes=2))

    def test_event_rejects_invalid_metrics_and_missing_article(self):
        with self.assertRaises(ValueError):
            self.r.record_event(event_id='bad', event_type='POLICY', direction=1, impact_strength=1.1,
                confidence=.5, novelty=.5, uncertainty=.5, a_share_relevance=.5,
                evidence_article_ids=['missing'], affected_instruments=[], analyst_id='a', analyzed_at=NOW)

    def test_event_metrics_reject_booleans_and_non_finite_numbers(self):
        article = self.article()
        base = dict(event_id='bad-metric', event_type='POLICY', direction=1,
            impact_strength=0.5, confidence=0.5, novelty=0.5, uncertainty=0.5,
            a_share_relevance=0.5, evidence_article_ids=[article.article_id],
            affected_instruments=[], analyst_id='analyst', analyzed_at=NOW)
        for field, value in (('confidence', True), ('impact_strength', False),
                             ('novelty', float('nan')), ('uncertainty', float('inf')),
                             ('a_share_relevance', float('-inf'))):
            with self.subTest(field=field, value=value):
                args = dict(base)
                args[field] = value
                with self.assertRaises(ValueError):
                    self.r.record_event(**args)

    def test_repeated_sources_do_not_create_independent_content_hashes(self):
        a = self.article()
        b = self.article(source='media-1', ext='copy-2')
        self.assertEqual(a.content_sha256, b.content_sha256)
        self.assertEqual(a.story_id, b.story_id)

if __name__ == '__main__': unittest.main()

import unittest
from qiyun.news_intelligence import analyze_news
from qiyun.rss_news_connector import RSSNewsConnector

class NewsIntelligenceTests(unittest.TestCase):
    def test_multilingual_policy_event_maps_aliases_and_stays_research_only(self):
        result = analyze_news(title='中国新能源补贴政策出台', summary='政策支持电池产业增长',
            aliases={'600000.SH': ('电池产业',), '510300.SH': ('沪深300',)},
            source_trust='OFFICIAL', is_official=True)
        self.assertEqual(result.event_type, 'FISCAL_POLICY')
        self.assertEqual(result.direction, 1)
        self.assertEqual(result.affected_instruments, ('600000.SH',))
        self.assertFalse(result.executable)

    def test_rumor_increases_uncertainty_and_unverified_source_lowers_confidence(self):
        result = analyze_news(title='Rumor: possible export control', summary='unconfirmed report',
            aliases={}, source_trust='UNVERIFIED', is_official=False)
        self.assertGreaterEqual(result.uncertainty, 0.8)
        self.assertLess(result.confidence, 0.2)

    def test_duplicate_story_has_zero_novelty(self):
        title, summary = '央行降息', '货币政策降息'
        first = analyze_news(title=title, summary=summary, aliases={}, source_trust='OFFICIAL', is_official=True)
        second = analyze_news(title=title, summary=summary, aliases={}, source_trust='OFFICIAL', is_official=True,
            prior_story_hashes=(first.content_sha256,))
        self.assertEqual(second.novelty, 0.0)


    def test_rss_connector_enforces_domain_allowlist_and_parses_metadata_only(self):
        feed = b'<?xml version="1.0"?><rss version="2.0"><channel><item><title>Policy update</title><link>https://news.example.org/story/1</link><pubDate>Tue, 22 Dec 2026 10:00:00 +0000</pubDate><description>Summary only</description></item></channel></rss>'
        connector = RSSNewsConnector(allowed_domains=('example.org',), fetcher=lambda *_: feed)
        rows = connector.fetch_metadata('https://news.example.org/rss.xml')
        self.assertEqual(rows[0]['title'], 'Policy update')
        self.assertFalse(rows[0]['raw_text_persisted'])
        with self.assertRaises(PermissionError):
            connector.fetch_metadata('https://evil.example/rss.xml')


    def test_rss_connector_rejects_xml_entities(self):
        payload = b'<!DOCTYPE rss [<!ENTITY x "boom">]><rss />'
        connector = RSSNewsConnector(allowed_domains=('example.org',), fetcher=lambda *_: payload)
        with self.assertRaises(ValueError): connector.fetch_metadata('https://news.example.org/feed')

    def test_alias_values_must_be_nonempty_sequences_not_strings(self):
        with self.assertRaises(ValueError):
            analyze_news(title='battery policy', summary='', aliases={'600000.SH': 'battery'},
                source_trust='OFFICIAL', is_official=True)
        with self.assertRaises(ValueError):
            analyze_news(title='battery policy', summary='', aliases={'600000.SH': ('',)},
                source_trust='OFFICIAL', is_official=True)
        with self.assertRaises(ValueError):
            analyze_news(title='battery policy', summary='', aliases={'600000.SH': ()},
                source_trust='OFFICIAL', is_official=True)

    def test_invalid_source_tier_rejected(self):
        with self.assertRaises(ValueError):
            analyze_news(title='x', summary='', aliases={}, source_trust='UNKNOWN', is_official=False)

if __name__ == '__main__': unittest.main()

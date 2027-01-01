import json
import unittest
from urllib.parse import urlparse, parse_qs
from qiyun.public_research_sources import (
    CrossrefDiscoveryConnector, ArxivDiscoveryConnector, GitHubRepositoryDiscoveryConnector,
)

class PublicResearchPaginationTests(unittest.TestCase):
    def test_crossref_offset_cursor(self):
        payload = {"message": {"total-results": 3, "items": [
            {"DOI": "10.1000/one", "title": ["One"], "abstract": ""}
        ]}}
        urls = []
        def fetch(url, timeout):
            urls.append(url)
            return json.dumps(payload).encode()
        connector = CrossrefDiscoveryConnector(fetcher=fetch)
        records, cursor = connector.search_page("momentum", limit=1)
        self.assertEqual(len(records), 1)
        self.assertEqual(cursor, "1")
        connector.search_page("momentum", limit=1, cursor=cursor)
        self.assertEqual(parse_qs(urlparse(urls[1]).query)["offset"], ["1"])

    def test_arxiv_start_cursor(self):
        payload = b'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"><opensearch:totalResults>3</opensearch:totalResults><entry><title>One</title><summary>momentum</summary><link href="https://arxiv.org/abs/1" rel="alternate"/></entry></feed>'''
        urls = []
        connector = ArxivDiscoveryConnector(fetcher=lambda url, timeout: (urls.append(url) or payload))
        _, cursor = connector.search_page("momentum", limit=1)
        self.assertEqual(cursor, "1")
        connector.search_page("momentum", limit=1, cursor=cursor)
        self.assertEqual(parse_qs(urlparse(urls[1]).query)["start"], ["1"])

    def test_github_page_cursor(self):
        payload = {"total_count": 3, "items": [
            {"html_url": "https://github.com/example/one", "full_name": "example/one",
             "description": "momentum", "license": {"spdx_id": "MIT"}, "topics": []}
        ]}
        urls = []
        connector = GitHubRepositoryDiscoveryConnector(
            fetcher=lambda url, timeout: (urls.append(url) or json.dumps(payload).encode()))
        _, cursor = connector.search_page("quant", limit=1)
        self.assertEqual(cursor, "2")
        connector.search_page("quant", limit=1, cursor=cursor)
        self.assertEqual(parse_qs(urlparse(urls[1]).query)["page"], ["2"])

if __name__ == "__main__":
    unittest.main()

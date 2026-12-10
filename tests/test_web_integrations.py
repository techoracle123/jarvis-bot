import json
import unittest
from unittest.mock import patch

from actions import web_search


class _Response:
    status = 200

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size=-1):
        return self.body


class WebIntegrationTests(unittest.TestCase):
    def test_news_rss_parses_and_labels_publisher_headlines(self):
        xml = b'''<rss><channel><item><title>Delta flood update</title><link>https://publisher.example/story</link><description>Officials issued an update.</description><pubDate>Mon, 08 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'''
        with patch.object(web_search, "_NEWS_FEEDS", (("Test Publisher", "https://publisher.example/feed"),)), \
             patch.object(web_search, "_read_news_feed", return_value=[{"title": "Delta flood update", "snippet": "Officials issued an update.", "url": "https://publisher.example/story", "source": "Test Publisher", "published": "Mon, 08 Dec 2026 10:00:00 GMT"}]):
            result = web_search._rss_news("Delta flood")
        self.assertIn("Direct publisher RSS", result)
        self.assertIn("Test Publisher", result)
        self.assertIn("https://publisher.example/story", result)

    def test_news_rss_atom_entry_supports_link_href(self):
        atom = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom headline</title><link href="https://news.example/story"/><summary>Short summary</summary></entry></feed>'''
        with patch("actions.web_search.urllib.request.urlopen", return_value=_Response(atom)):
            result = web_search._read_news_feed("Atom Source", "https://news.example/feed")
        self.assertEqual(result[0]["title"], "Atom headline")
        self.assertEqual(result[0]["url"], "https://news.example/story")

    def test_job_api_lists_jobs_and_discloses_remote_scope(self):
        payload = {"jobs": [{"title": "Python Engineer", "companyName": "Example", "guid": "https://jobs.example/1", "pubDate": "2026-12-08", "location": "Remote — Nigeria"}]}
        with patch("actions.web_search.urllib.request.urlopen", return_value=_Response(json.dumps(payload).encode())):
            result = web_search._jobs("Python Engineer")
        self.assertIn("Python Engineer", result)
        self.assertIn("Himalayas", result)
        self.assertIn("not a complete job board", result)
        self.assertIn("https://jobs.example/1", result)

    def test_job_api_failure_is_not_reported_as_empty_success(self):
        with patch("actions.web_search.urllib.request.urlopen", side_effect=TimeoutError):
            result = web_search._jobs("Designer")
        self.assertIn("unavailable", result)
        self.assertIn("No listings were verified", result)

    def test_web_search_routes_jobs_mode(self):
        with patch.object(web_search, "_jobs", return_value="job result") as jobs:
            result = web_search.web_search({"query": "designer", "mode": "jobs"})
        jobs.assert_called_once_with("designer")
        self.assertIn("job result", result)


if __name__ == "__main__":
    unittest.main()

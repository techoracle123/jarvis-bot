import unittest

from jarvis_bot.config import Settings
from jarvis_bot.core.news import NewsItem, NewsService, StaticNewsProvider


class NewsTests(unittest.TestCase):
    def test_startup_has_no_news_by_default(self):
        svc = NewsService(settings=Settings(news_enabled=False))
        text, items = svc.startup_briefing()
        self.assertEqual(items, [])
        self.assertIn("news is disabled", text.lower())

    def test_startup_includes_news_when_enabled(self):
        svc = NewsService(settings=Settings(news_enabled=True))
        text, items = svc.startup_briefing()
        self.assertTrue(items)
        self.assertIn("briefing", text.lower())

    def test_fetch_refuses_when_disabled(self):
        svc = NewsService(settings=Settings(news_enabled=False))
        self.assertEqual(svc.fetch(), [])

    def test_explicit_request_works_when_disabled(self):
        svc = NewsService(settings=Settings(news_enabled=False))
        items = svc.fetch(force=True)
        self.assertTrue(items)

    def test_enable_disable(self):
        s = Settings(news_enabled=False)
        svc = NewsService(settings=s)
        svc.enable()
        self.assertTrue(svc.available())
        svc.disable()
        self.assertFalse(svc.available())

    def test_custom_provider(self):
        provider = StaticNewsProvider([NewsItem("hello", "test")])
        svc = NewsService(provider=provider, settings=Settings(news_enabled=True))
        self.assertEqual(len(svc.fetch()), 1)


if __name__ == "__main__":
    unittest.main()

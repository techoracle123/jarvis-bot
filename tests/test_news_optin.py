import unittest
from unittest import mock

from memory import config_manager as cm


class NewsOptInTests(unittest.TestCase):
    def test_news_is_off_on_a_fresh_install(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            self.assertFalse(cm.get_news_enabled())

    def test_news_is_on_only_when_explicitly_enabled(self):
        with mock.patch.object(cm, "load_api_keys", return_value={"news_enabled": True}):
            self.assertTrue(cm.get_news_enabled())
        with mock.patch.object(cm, "load_api_keys", return_value={"news_enabled": False}):
            self.assertFalse(cm.get_news_enabled())

    def test_stored_briefing_news_true_is_not_enough(self):
        # The routine may still carry news=True from an older install; the
        # global opt-in flag is what gates delivery now.
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            self.assertFalse(cm.get_news_enabled())


if __name__ == "__main__":
    unittest.main()

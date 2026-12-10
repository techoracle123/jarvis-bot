import json
import tempfile
import unittest
from pathlib import Path

from jarvis_bot import config


class ConfigTests(unittest.TestCase):
    def test_defaults_are_safe(self):
        s = config.default_settings()
        self.assertFalse(s.news_enabled, "news must be opt-in on a fresh install")
        self.assertEqual(s.interruption_sensitivity, "fast")
        self.assertEqual(s.centrepiece, "face")
        self.assertGreater(s.project_builder_max_steps, 0)

    def test_missing_file_yields_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            s = config.load_settings(Path(d) / "nope.json")
        self.assertFalse(s.news_enabled)
        self.assertEqual(s.interruption_sensitivity, "fast")

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            s = config.Settings(news_enabled=True, centrepiece="arc_reactor")
            config.save_settings(s, p)
            loaded = config.load_settings(p)
        self.assertTrue(loaded.news_enabled)
        self.assertEqual(loaded.centrepiece, "arc_reactor")

    def test_invalid_values_normalized(self):
        s = config.Settings(interruption_sensitivity="turbo", centrepiece="pyramid", theme="neon")
        n = s.normalized()
        self.assertEqual(n.interruption_sensitivity, "fast")
        self.assertEqual(n.centrepiece, "face")
        self.assertEqual(n.theme, "dark")

    def test_save_rejects_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            s = config.Settings(sample_rate=0)
            with self.assertRaises(ValueError):
                config.save_settings(s, Path(d) / "bad.json")

    def test_is_news_enabled(self):
        self.assertFalse(config.is_news_enabled(config.Settings(news_enabled=False)))
        self.assertTrue(config.is_news_enabled(config.Settings(news_enabled=True)))

    def test_partial_file_does_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            p.write_text(json.dumps({"news_enabled": True, "unknown_key": 5}))
            s = config.load_settings(p)
        self.assertTrue(s.news_enabled)
        self.assertEqual(s.centrepiece, "face")


if __name__ == "__main__":
    unittest.main()

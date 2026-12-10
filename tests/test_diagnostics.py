import unittest

from jarvis_bot.config import Settings
from jarvis_bot.core.diagnostics import collect_diagnostics


class DiagnosticsTests(unittest.TestCase):
    def test_collect_shape(self):
        report = collect_diagnostics(Settings())
        d = report.as_dict()
        for key in ("generated_at", "app_version", "python", "platform", "qt", "audio", "settings", "checks", "notes"):
            self.assertIn(key, d)

    def test_settings_do_not_leak_secrets(self):
        report = collect_diagnostics(Settings(tts_voice="voice-00"))
        text = report.render_text()
        self.assertNotIn("voice-00", text)
        self.assertNotIn("token", text.lower())

    def test_render_text(self):
        text = collect_diagnostics(Settings()).render_text()
        self.assertIn("Adesuwa diagnostics", text)
        self.assertIn("interruption sensitivity", text)

    def test_honest_hardware_notes(self):
        report = collect_diagnostics(Settings())
        # In this environment there is no audio device; the report must say so
        # rather than claim live verification.
        blob = " ".join(report.notes)
        self.assertTrue(
            "not possible" in blob or "No capture backend" in blob or "unavailable" in blob,
            blob,
        )

    def test_qt_status_reported(self):
        report = collect_diagnostics(Settings())
        self.assertIn(report.qt["status"], {"unavailable", "core-available", "gui-available", "widgets-available"})


if __name__ == "__main__":
    unittest.main()

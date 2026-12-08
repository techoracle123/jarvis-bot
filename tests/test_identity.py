import unittest

from core.identity import DEFAULT_ASSISTANT_NAME, normalize_assistant_name
from memory.config_manager import DEFAULT_VOICE


class AssistantIdentityTests(unittest.TestCase):
    def test_default_is_adesuwa(self):
        self.assertEqual(DEFAULT_ASSISTANT_NAME, "Adesuwa")
        self.assertEqual(normalize_assistant_name(None), "Adesuwa")
        self.assertEqual(normalize_assistant_name(""), "Adesuwa")

    def test_old_builtin_names_migrate_but_custom_names_remain(self):
        self.assertEqual(normalize_assistant_name("JARVIS"), "Adesuwa")
        self.assertEqual(normalize_assistant_name("J.A.R.V.I.S."), "Adesuwa")
        self.assertEqual(normalize_assistant_name("Friday"), "Friday")

    def test_new_persona_uses_a_valid_feminine_default_voice(self):
        self.assertEqual(DEFAULT_VOICE, "Kore")

    def test_display_name_is_bounded(self):
        self.assertEqual(len(normalize_assistant_name("x" * 100)), 48)


if __name__ == "__main__":
    unittest.main()

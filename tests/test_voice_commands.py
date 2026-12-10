import unittest

from core.voice_commands import BargeInGate, parse_voice_command


class VoiceCommandTests(unittest.TestCase):
    def test_timed_mic_privacy_pause(self):
        command = parse_voice_command("Hey Adesuwa, stop listening for 5 minutes")
        self.assertEqual((command.action, command.duration_seconds), ("mute_mic", 300))

    def test_mute_without_duration_uses_safe_temporary_default(self):
        command = parse_voice_command("go mute")
        self.assertEqual((command.action, command.duration_seconds), ("mute_mic", 300))
        self.assertEqual(parse_voice_command("Adesuwa, go to sleep for ten minutes").duration_seconds, 600)
        self.assertEqual(parse_voice_command("pause listening").action, "mute_mic")

    def test_unmute_and_resume_phrases(self):
        self.assertEqual(parse_voice_command("unmute the microphone").action, "unmute_mic")
        self.assertEqual(parse_voice_command("resume listening").action, "unmute_mic")

    def test_quiet_output_does_not_mute_the_microphone(self):
        command = parse_voice_command("keep quiet for 2 minutes")
        self.assertEqual((command.action, command.duration_seconds), ("quiet_output", 120))
        self.assertEqual(parse_voice_command("resume speaking").action, "resume_output")

    def test_stop_speaking_is_one_response_only(self):
        command = parse_voice_command("stop speaking")
        self.assertEqual((command.action, command.duration_seconds), ("quiet_output", 0))

    def test_teaching_mode_controls(self):
        self.assertEqual(parse_voice_command("Hey Adesuwa, teaching mode on").action,
                         "teaching_mode_on")
        self.assertEqual(parse_voice_command("be my teaching assistant").action,
                         "teaching_mode_on")
        self.assertEqual(parse_voice_command("teaching mode off").action,
                         "teaching_mode_off")
        self.assertIsNone(parse_voice_command("what is the meaning of photosynthesis"))

    def test_persistent_listen_only_and_resume_phrases(self):
        self.assertEqual(parse_voice_command("Adesuwa, listen quietly").action, "listen_only_on")
        self.assertEqual(parse_voice_command("stay in listening mode").action, "listen_only_on")
        for phrase in ("listen without talking", "listen but don't speak", "listen and don't talk",
                       "stay silent while I speak", "hear me but don't reply", "just listen"):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_voice_command(phrase).action, "listen_only_on")
        self.assertEqual(parse_voice_command("Adesuwa, what's up").action, "resume_output")
        self.assertEqual(parse_voice_command("you can talk now").action, "resume_output")

    def test_more_natural_listen_only_phrases(self):
        for phrase in ("listen mode", "listen mode only", "listen only mode", "listen-only mode",
                       "go listen only", "enter listen only mode", "quiet listen", "quiet listening",
                       "silent listening", "only listen", "listen to me", "don't reply to me",
                       "don't answer me", "no replies", "stop replying", "don't speak until I say",
                       "stay quiet and listen"):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_voice_command(phrase).action, "listen_only_on")

    def test_more_natural_resume_phrases(self):
        for phrase in ("resume voice", "resume replies", "you can reply now", "you can speak now",
                       "talk to me", "speak to me", "stop listen only", "exit listen only",
                       "leave listen only", "normal mode", "back to normal"):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_voice_command(phrase).action, "resume_output")

    def test_diagnostics_phrases_report_the_mode_state(self):
        for phrase in ("what mode are you in", "mode status", "diagnostics",
                       "system check", "report your modes"):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_voice_command(phrase).action, "diagnostics")

    def test_normal_conversation_is_not_treated_as_a_control(self):
        self.assertIsNone(parse_voice_command("Can you explain how microphone mute works?"))
        self.assertIsNone(parse_voice_command("Tell me why people keep quiet."))

    def test_barge_in_requires_consecutive_non_echo_frames(self):
        gate = BargeInGate()
        self.assertIsNone(gate.feed(True, b"a", 3))
        self.assertIsNone(gate.feed(True, b"b", 3))
        self.assertIsNone(gate.feed(False, b"echo", 3))
        self.assertIsNone(gate.feed(True, b"c", 3))
        self.assertIsNone(gate.feed(True, b"d", 3))
        self.assertEqual(gate.feed(True, b"e", 3), [b"c", b"d", b"e"])


if __name__ == "__main__":
    unittest.main()

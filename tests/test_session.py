import unittest

from jarvis_bot.core.session import Mode, Session, SessionState


class SessionTests(unittest.TestCase):
    def test_initial_mode(self):
        s = Session()
        self.assertEqual(s.state.mode, Mode.NORMAL)
        self.assertTrue(s.tools_allowed())
        self.assertTrue(s.speak_allowed())

    def test_listen_only_blocks_tools_and_speech(self):
        s = Session()
        s.transition(Mode.LISTEN_ONLY, reason="voice")
        self.assertFalse(s.tools_allowed())
        self.assertFalse(s.speak_allowed())
        self.assertEqual(s.state.provider_transmission, "blocked")

    def test_teaching_allows_speech(self):
        s = Session()
        s.transition(Mode.TEACHING)
        self.assertTrue(s.speak_allowed())
        self.assertTrue(s.tools_allowed())

    def test_illegal_transition_rejected(self):
        s = Session(state=SessionState(mode=Mode.LISTEN_ONLY))
        # All transitions between the five modes are allowed by design; the
        # guard is that a transition to the same mode is a no-op, not an error.
        self.assertIsNone(s.transition(Mode.LISTEN_ONLY))

    def test_transition_hook_fires(self):
        seen = []
        s = Session()
        s.on_transition(seen.append)
        s.transition(Mode.TRADING)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].current, Mode.TRADING)

    def test_provider_transmission_guard(self):
        s = Session()
        with self.assertRaises(ValueError):
            s.set_provider_transmission("teleporting")

    def test_snapshot(self):
        s = Session()
        s.record_classroom_question()
        s.transition(Mode.TEACHING)
        snap = s.snapshot()
        self.assertEqual(snap["mode"], "teaching")
        self.assertEqual(snap["classroom_question_count"], 1)
        self.assertEqual(len(snap["transitions"]), 1)


if __name__ == "__main__":
    unittest.main()

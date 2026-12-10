import unittest

from jarvis_bot.core.session import Mode
from jarvis_bot.core.teaching import TeachingEngine


class TeachingTests(unittest.TestCase):
    def test_osr_answer(self):
        engine = TeachingEngine()
        engine.start()
        answer = engine.answer("what does OSR mean?")
        self.assertTrue(answer.known)
        self.assertEqual(answer.matched_term, "OSR")
        self.assertIn("Open Source Robotics", answer.answer)
        self.assertIn("OSR", answer.spoken)

    def test_other_terms(self):
        engine = TeachingEngine()
        for term in ("API", "HTTP", "SQL", "SOLID"):
            answer = engine.answer(f"explain {term}")
            self.assertTrue(answer.known, term)
            self.assertEqual(answer.matched_term, term)

    def test_unknown_is_honest(self):
        engine = TeachingEngine()
        answer = engine.answer("what is the meaning of life?")
        self.assertFalse(answer.known)
        self.assertIn("do not have", answer.answer)

    def test_counts_questions(self):
        engine = TeachingEngine()
        engine.answer("what is RAM?")
        engine.answer("what is ROM?")
        self.assertEqual(engine.questions_answered, 2)

    def test_return_to_listen_only(self):
        engine = TeachingEngine()
        engine.start(return_mode=Mode.LISTEN_ONLY)
        answer = engine.answer("what is CPU?")
        self.assertTrue(answer.return_to_listen_only)
        self.assertEqual(engine.finish_answer(), Mode.LISTEN_ONLY)

    def test_inactive_returns_none(self):
        engine = TeachingEngine()
        self.assertIsNone(engine.finish_answer())

    def test_stop(self):
        engine = TeachingEngine()
        engine.start()
        engine.stop()
        self.assertFalse(engine.active)

    def test_as_dict(self):
        engine = TeachingEngine()
        d = engine.answer("what is GUI?").as_dict()
        self.assertIn("matched_term", d)


if __name__ == "__main__":
    unittest.main()

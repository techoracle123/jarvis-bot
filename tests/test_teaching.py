import unittest

from core.teaching import is_addressed_to_assistant, normalize, teaching_reply_guidance


class TeachingAddressTests(unittest.TestCase):
    def test_name_alone_is_enough(self):
        for phrase in ("Adesuwa, what does this mean?",
                       "adesuwa can you explain this",
                       "hey ADESUWA — what do you think?",
                       "Adesuwa"):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_addressed_to_assistant(phrase))

    def test_classroom_rhetorical_questions_are_not_addressed(self):
        # These are what a teacher says to the class. Answering them is the
        # exact behaviour teaching mode removes.
        for phrase in ("Now class, what does this mean?",
                       "Can anyone tell me what photosynthesis is?",
                       "Why do we use a loop here?",
                       "What is the capital of France?",
                       "So how does this work?",
                       "Any questions?"):
            with self.subTest(phrase=phrase):
                self.assertFalse(is_addressed_to_assistant(phrase))

    def test_explicit_requests_for_its_view_are_addressed(self):
        for phrase in ("what do you think about this?",
                       "your thoughts on that",
                       "can you explain this one?",
                       "do you agree with that?",
                       "what would you say?"):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_addressed_to_assistant(phrase))

    def test_name_must_be_a_whole_word(self):
        self.assertFalse(is_addressed_to_assistant("the adesuwanese delegation arrived"))

    def test_custom_assistant_name_is_used(self):
        self.assertTrue(is_addressed_to_assistant("Jarvis, what is this?", "Jarvis"))
        self.assertFalse(is_addressed_to_assistant("Adesuwa, what is this?", "Jarvis"))

    def test_empty_input_is_never_addressed(self):
        self.assertFalse(is_addressed_to_assistant(""))
        self.assertFalse(is_addressed_to_assistant(None))

    def test_normalize_handles_curly_apostrophes_and_spaces(self):
        self.assertEqual(normalize("  What's   up  "), "what's up")
        self.assertEqual(normalize("What’s up"), "what's up")

    def test_guidance_asks_for_concise_classroom_answers(self):
        text = teaching_reply_guidance().lower()
        self.assertIn("concisely", text)
        self.assertIn("example", text)


if __name__ == "__main__":
    unittest.main()

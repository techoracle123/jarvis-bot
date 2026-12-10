import unittest

from core.emotion import infer_emotion


class EmotionCueTests(unittest.TestCase):
    def test_explicit_congratulations_smiles(self):
        self.assertEqual(infer_emotion("Congratulations, that's wonderful!"), "happy")

    def test_condolence_is_sad_and_empathetic(self):
        self.assertEqual(infer_emotion("I'm sorry for your loss."), "sad")

    def test_clear_worry_uses_anxious_expression(self):
        self.assertEqual(infer_emotion("I'm worried about this."), "anxious")
        self.assertEqual(infer_emotion("I’m anxious about this."), "anxious")

    def test_urgent_hazard_uses_concerned_expression(self):
        self.assertEqual(infer_emotion("There is immediate danger."), "concerned")

    def test_amused_and_skeptical_cues(self):
        self.assertEqual(infer_emotion("That is hilarious, haha."), "amused")
        self.assertEqual(infer_emotion("I'm not convinced by that claim."), "skeptical")

    def test_factual_sentences_remain_neutral(self):
        self.assertEqual(infer_emotion("The report contains three sections."), "neutral")


if __name__ == "__main__":
    unittest.main()

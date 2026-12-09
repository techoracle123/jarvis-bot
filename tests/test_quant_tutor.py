import unittest

from actions.quant_tutor import quant_tutor


class QuantTutorTests(unittest.TestCase):
    def test_known_metric_explains_limits(self):
        result = quant_tutor({"topic": "drawdown"})
        self.assertIn("largest peak-to-trough", result)
        self.assertIn("intrabar", result)

    def test_unknown_term_does_not_invent_a_definition(self):
        result = quant_tutor({"topic": "secret alpha oscillator"})
        self.assertIn("don't have a vetted explanation", result)


if __name__ == "__main__":
    unittest.main()

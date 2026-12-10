import re
import unittest

from tests.test_intelligence import _chop, _downtrend, _uptrend
from trading import plan_chart


class PlanChartTests(unittest.TestCase):
    def _plan(self, rows):
        from trading.intelligence import build_trade_plan, norm_candles
        return build_trade_plan("EURUSD", norm_candles(rows))

    def test_renders_an_svg(self):
        svg = plan_chart.build_plan_svg(self._plan(_uptrend()), _uptrend())
        self.assertTrue(svg.startswith("<svg"))
        self.assertTrue(svg.endswith("</svg>"))
        self.assertIn("entry", svg)
        self.assertIn("stop", svg)
        self.assertIn("target", svg)

    def test_no_candles_raises_rather_than_drawing_nothing(self):
        with self.assertRaises(ValueError):
            plan_chart.build_plan_svg(self._plan(_uptrend()), [])

    def test_a_neutral_plan_still_draws_the_chart(self):
        svg = plan_chart.build_plan_svg(self._plan(_chop()), _chop())
        self.assertIn("<svg", svg)
        self.assertIn("conviction", svg)

    def test_short_plans_label_the_same_levels(self):
        svg = plan_chart.build_plan_svg(self._plan(_downtrend()), _downtrend())
        self.assertIn("stop", svg)
        self.assertIn("target", svg)

    def test_volume_strip_appears_only_when_volume_exists(self):
        # The volume strip is a bar with a bounded height, not a full-width rect.
        rows = _uptrend()
        svg = plan_chart.build_plan_svg(self._plan(rows), rows)
        self.assertRegex(svg, r'<rect x="[\d.]+" y="[\d.]+" width="[\d.]+" height="[\d.]+" fill="#1b2836"/>')
        bare = [dict(row, volume=0) for row in rows]
        svg_no_volume = plan_chart.build_plan_svg(self._plan(bare), bare)
        self.assertNotIn('fill="#1b2836"', svg_no_volume)

    def test_symbol_is_escaped(self):
        plan = self._plan(_uptrend())
        plan["symbol"] = "<script>"
        svg = plan_chart.build_plan_svg(plan, _uptrend())
        self.assertNotIn("<script>", svg)
        self.assertIn("&lt;script&gt;", svg)

    def test_no_nan_or_inf_reaches_the_svg(self):
        svg = plan_chart.build_plan_svg(self._plan(_uptrend()), _uptrend())
        # Attributes only: the words "hypothesis"/"financial" are legitimate text.
        self.assertIsNone(re.search(r'(?:y|height|width)="[^"]*(?:nan|inf|None)', svg, re.IGNORECASE))
        self.assertIsNone(re.search(r'\b(?:nan|inf|None)\b', svg))


if __name__ == "__main__":
    unittest.main()

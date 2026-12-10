"""Risk-based sizing: arithmetic, always rounded down, never invented."""
from __future__ import annotations

import unittest

from trading import sizing


class PositionSizeTests(unittest.TestCase):
    def test_the_arithmetic_is_exact(self):
        # 10,000 at 1% = 100 risk; the stop is 0.01 away, so 100 / 0.01 = 10,000 units.
        out = sizing.position_size(equity=10_000, risk_percent=1.0, entry=1.00, stop=0.99)
        self.assertEqual(out["units"], 10_000.0)
        self.assertEqual(out["risk_amount"], 100.0)

    def test_the_size_rounds_down_never_up(self):
        """A risk rule that rounds up is not the rule."""
        out = sizing.position_size(equity=10_000, risk_percent=1.0,
                                   entry=1.00, stop=0.9987, precision=2)
        raw = 100 / 0.0013
        self.assertLess(out["units"], raw)
        self.assertLessEqual(out["risk_amount"], 100.0)
        # and it must not round up to the next cent
        self.assertEqual(out["units"], round(raw // 0.01 * 0.01, 2))

    def test_a_wider_stop_means_a_smaller_size(self):
        tight = sizing.position_size(equity=10_000, risk_percent=1.0, entry=1.0, stop=0.995)
        wide = sizing.position_size(equity=10_000, risk_percent=1.0, entry=1.0, stop=0.95)
        self.assertGreater(tight["units"], wide["units"])

    def test_risk_percent_scales_the_size(self):
        one = sizing.position_size(equity=10_000, risk_percent=1.0, entry=1.0, stop=0.99)
        two = sizing.position_size(equity=10_000, risk_percent=2.0, entry=1.0, stop=0.99)
        self.assertAlmostEqual(two["units"], one["units"] * 2, places=6)

    def test_unit_value_is_respected(self):
        """A contract where one unit moves 100× the price is not 1.0."""
        out = sizing.position_size(equity=10_000, risk_percent=1.0,
                                   entry=1.0, stop=0.99, unit_value=100.0)
        self.assertEqual(out["units"], 100.0)

    def test_bad_input_is_refused_with_a_reason(self):
        cases = [
            {"equity": 0, "risk_percent": 1, "entry": 1.0, "stop": 0.99},
            {"equity": -5, "risk_percent": 1, "entry": 1.0, "stop": 0.99},
            {"equity": 10_000, "risk_percent": 0, "entry": 1.0, "stop": 0.99},
            {"equity": 10_000, "risk_percent": 250, "entry": 1.0, "stop": 0.99},
            {"equity": 10_000, "risk_percent": 1, "entry": None, "stop": 0.99},
            {"equity": 10_000, "risk_percent": 1, "entry": 1.0, "stop": 1.0},
            {"equity": 10_000, "risk_percent": 1, "entry": 1.0, "stop": 0.99, "unit_value": 0},
        ]
        for kwargs in cases:
            with self.subTest(**kwargs):
                out = sizing.position_size(**kwargs)
                self.assertEqual(out["units"], 0.0)
                self.assertTrue(out["reason"])

    def test_a_stop_too_wide_for_the_account_is_refused(self):
        out = sizing.position_size(equity=100, risk_percent=1.0,
                                   entry=20_000.0, stop=19_000.0, precision=2)
        self.assertEqual(out["units"], 0.0)
        self.assertIn("less than one tradeable unit", out["reason"])

    def test_nan_and_infinity_are_not_numbers(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad=bad):
                out = sizing.position_size(equity=bad, risk_percent=1, entry=1.0, stop=0.99)
                self.assertEqual(out["units"], 0.0)


class RiskReportTests(unittest.TestCase):
    def test_without_equity_no_size_is_invented(self):
        text = sizing.risk_report({"entry": 1.045, "stop": 1.03184})
        self.assertIn("not computed", text)
        self.assertIn("no account equity", text)

    def test_with_equity_it_names_the_risk_and_the_gap_risk(self):
        text = sizing.risk_report({"entry": 1.045, "stop": 1.03184},
                                  equity=10_000, risk_percent=1.0)
        self.assertIn("units", text)
        self.assertIn("gapped through", text)
        self.assertIn("not a position", text)

    def test_a_plan_without_a_stop_says_so(self):
        self.assertIn("no stop", sizing.risk_report({"bias": "neutral"}))


if __name__ == "__main__":
    unittest.main()

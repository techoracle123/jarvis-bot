from __future__ import annotations

import unittest

from trading.forecast import detect_patterns, price_projection


def trend_candles(count: int = 120, step: float = .001):
    rows = []
    for i in range(count):
        close = 100 + i * step
        rows.append({"epoch": i * 60, "open": close - step * .25,
                     "high": close + step, "low": close - step,
                     "close": close})
    return rows


class ForecastTests(unittest.TestCase):
    def test_projection_is_explicitly_bounded_and_audited_against_naive(self):
        result = price_projection(trend_candles())
        self.assertTrue(result["available"])
        self.assertEqual(result["horizon_bars"], 3)
        self.assertGreater(result["point_estimate"], result["last_close"])
        self.assertGreater(result["validation_origins"], 0)
        self.assertIn("not a confidence interval", result["range_method"])
        self.assertIn("not a probability", result["note"])
        self.assertNotIn("probability", result)

    def test_projection_needs_enough_candles(self):
        result = price_projection(trend_candles(25))
        self.assertFalse(result["available"])
        self.assertIsNone(result.get("point_estimate"))

    def test_horizon_is_clamped(self):
        self.assertEqual(price_projection(trend_candles(), 200)["horizon_bars"], 12)

    def test_breakout_pattern_is_descriptive(self):
        candles = trend_candles(30)
        candles[-1]["open"] = candles[-2]["close"]
        candles[-1]["close"] = candles[-2]["high"] + .05
        candles[-1]["high"] = candles[-1]["close"] + .01
        candles[-1]["low"] = candles[-1]["open"] - .01
        patterns = detect_patterns(candles)
        self.assertTrue(any("20-bar high" in item for item in patterns))
        self.assertTrue(all(isinstance(item, str) for item in patterns))

    def test_inside_bar_flag(self):
        candles = trend_candles(40)
        candles[-2].update(open=101, high=102, low=100, close=101.5)
        candles[-1].update(open=101.1, high=101.8, low=100.5, close=101.3)
        self.assertTrue(any("Inside bar" in item for item in detect_patterns(candles)))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import math
import unittest

from trading.analysis import analyze, format_report
from trading.forecast import _feature_vector, train_quant_model


def market_history(count=240):
    rows = []
    for i in range(count):
        close = 100 + .03 * i + 1.2 * math.sin(i / 6) + .35 * math.sin(i / 2.3)
        open_price = close - .25 * math.sin(i / 3)
        rows.append({"epoch": i * 60, "open": open_price,
                     "high": max(open_price, close) + .25,
                     "low": min(open_price, close) - .25,
                     "close": close})
    return rows


class QuantLearningTests(unittest.TestCase):
    def test_direction_model_trains_and_uses_chronological_holdout(self):
        result = train_quant_model(market_history())
        self.assertTrue(result["available"], result)
        self.assertGreaterEqual(result["fit_origins"], 40)
        self.assertGreaterEqual(result["validation_origins"], 15)
        self.assertGreaterEqual(result["test_origins"], 20)
        self.assertLessEqual(result["up_score_pct"], 100)
        self.assertGreaterEqual(result["up_score_pct"], 0)
        self.assertIn("uncalibrated model score", result["note"])
        self.assertIn("not a real-world probability", result["note"])
        self.assertGreaterEqual(result["test_brier_score"], 0)
        self.assertLessEqual(result["test_brier_score"], 1)

    def test_features_do_not_read_future_candles(self):
        rows = market_history()
        before = _feature_vector(rows, 100)
        rows[101]["close"] *= 1.1
        rows[150]["high"] *= 1.3
        after = _feature_vector(rows, 100)
        self.assertEqual(before, after)

    def test_fit_is_deterministic(self):
        rows = market_history()
        self.assertEqual(train_quant_model(rows), train_quant_model(rows))

    def test_market_analysis_can_include_trained_model_results(self):
        rows = market_history()
        market = {"symbol": "TEST", "display_name": "Test Market", "timeframe": "1h",
                  "granularity": 3600, "received_epoch": rows[-1]["epoch"] + 3600,
                  "quote": {"quote": rows[-1]["close"], "epoch": rows[-1]["epoch"] + 3600},
                  "candles": rows, "source": "fixture"}
        result = analyze(market, include_quant_model=True)
        self.assertTrue(result["quant_model"]["available"])
        report = format_report(result)
        self.assertIn("Historical quant model", report)
        self.assertIn("uncalibrated model score", report)

    def test_short_history_is_not_trained(self):
        result = train_quant_model(market_history(80))
        self.assertFalse(result["available"])
        self.assertIn("labelled historical origins", result["note"])


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import unittest
from pathlib import Path

from trading.research import (cross_market_report, market_profile, monte_carlo,
                              parameter_sensitivity, quality_report, save_research_card,
                              walk_forward)


def _series(n=240, drift=.0004, phase=0):
    rows = []
    value = 1.0
    for i in range(n):
        value *= 1 + drift + ((i % 7) - 3) * .0001 + phase
        rows.append({"epoch": i * 3600, "open": value * .999, "high": value * 1.002,
                     "low": value * .998, "close": value})
    return rows


class TradingResearchTests(unittest.TestCase):
    def test_quality_report_counts_duplicate_and_missing_time_bars(self):
        candles = _series(5)
        candles[2]["epoch"] = candles[1]["epoch"]
        result = quality_report(candles, 3600)
        self.assertEqual(result["duplicate_timestamps"], 1)
        self.assertFalse(result["ok"])

    def test_market_profile_returns_descriptive_regime_and_synthetic_stats(self):
        result = market_profile(_series(150))
        self.assertIn(result["regime"], {"uptrend structure", "downtrend structure", "mixed/range structure"})
        self.assertIn(result["volatility"], {"elevated", "compressed", "near baseline", "unknown"})
        self.assertIsNotNone(result["lag1_autocorrelation"])
        self.assertIn("jump_count", result)

    def test_cross_market_report_requires_aligned_history_and_disclaims_causality(self):
        left = _series(80, drift=.0005)
        right = _series(80, drift=.0005)
        result = cross_market_report({"A": left, "B": right})
        self.assertEqual(len(result["pairs"]), 1)
        self.assertGreater(result["pairs"][0]["correlation"], .9)
        self.assertIn("not causal", result["note"])

    def test_monte_carlo_is_reproducible_and_is_not_a_probability(self):
        trades = [{"return_pct": 2.0}, {"return_pct": -1.0}, {"return_pct": .5}]
        a = monte_carlo(trades, "fixed-seed")
        b = monte_carlo(trades, "fixed-seed")
        self.assertEqual(a, b)
        self.assertIn("Not a probability", a["note"])

    def test_walk_forward_reports_chronological_fixed_rule_folds(self):
        result = walk_forward(_series(240), "sma_crossover", {"fast_period": 5, "slow_period": 20})
        self.assertEqual(len(result["folds"]), 3)
        self.assertIn("not fitted", result["note"])
        self.assertTrue(all(fold["bars"] > 0 for fold in result["folds"]))

    def test_parameter_sensitivity_is_not_an_optimizer(self):
        result = parameter_sensitivity(_series(120), "sma_crossover", {"fast_period": 5, "slow_period": 20})
        self.assertGreater(len(result["results"]), 1)
        self.assertIn("not an optimized", result["note"])

    def test_research_card_embeds_reproducible_candles_and_hash(self):
        candles = _series(80)
        with tempfile.TemporaryDirectory() as temp:
            path = save_research_card("frxEURUSD", "1h", "sma_crossover", {}, candles,
                                      {"profit_factor": float("inf")}, {}, Path(temp))
            card = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(card["candles"]), 80)
        self.assertEqual(len(card["data_sha256"]), 64)
        self.assertEqual(card["result"]["profit_factor"], "infinity")
        self.assertIn("Deriv public", card["data_source"])


if __name__ == "__main__":
    unittest.main()

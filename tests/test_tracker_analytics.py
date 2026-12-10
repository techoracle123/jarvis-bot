"""Expectancy, profit factor, streaks and the per-instrument breakdown."""
from __future__ import annotations

import pathlib
import tempfile
import unittest

from trading import tracker


def _bars(closes):
    return [{"time": 1_700_000_000 + i * 3600, "open": c, "high": c, "low": c,
             "close": c, "volume": 1} for i, c in enumerate(closes)]


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        tracker._PATH = self._path
        self.tmp.cleanup()

    def _resolve(self, symbol, bias, entry, stop, target, closes):
        tracker.record_plan({"symbol": symbol, "bias": bias, "entry": entry,
                             "stop": stop, "target": target})
        tracker.update_tracked({symbol: _bars(closes)})

    def test_nothing_resolved_is_not_an_expectancy(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.99, "target": 1.02})
        out = tracker.analytics()
        self.assertIsNone(out["expectancy"])
        self.assertIn("no expectancy", tracker.format_analytics().casefold())

    def test_a_single_win_has_a_positive_expectancy(self):
        self._resolve("EURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])
        out = tracker.analytics()
        self.assertEqual(out["resolved"], 1)
        self.assertEqual(out["expectancy"], 0.02)
        self.assertEqual(out["avg_win_risk_units"], 0.02)
        self.assertIsNone(out["avg_loss_risk_units"])
        self.assertIn("undefined rather than infinite", tracker.format_analytics())

    def test_profit_factor_is_gross_win_over_gross_loss(self):
        # +0.02 then -0.01: profit factor 2.0
        self._resolve("EURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])
        self._resolve("GBPUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 0.98])
        out = tracker.analytics()
        self.assertEqual(out["profit_factor"], 2.0)
        self.assertEqual(out["expectancy"], round((0.02 - 0.01) / 2, 4))

    def test_a_loss_can_never_make_the_factor_infinite(self):
        self._resolve("EURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 0.98])
        self.assertEqual(tracker.analytics()["profit_factor"], 0.0)

    def test_streaks_follow_record_order(self):
        self._resolve("EURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])   # win
        self._resolve("GBPUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 0.98])   # loss
        self._resolve("USDJPY", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])   # win
        self._resolve("AUDUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])   # win
        out = tracker.analytics()
        self.assertEqual(out["best_win_streak"], 2)
        self.assertEqual(out["worst_loss_streak"], 1)

    def test_the_breakdown_is_per_plain_symbol(self):
        """frxEURUSD and EURUSD are one instrument, not two."""
        self._resolve("frxEURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])
        self._resolve("EURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 0.98])
        rows = tracker.analytics()["by_symbol"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["symbol"], "EURUSD")
        self.assertEqual(rows[0]["resolved"], 2)

    def test_the_report_carries_its_sample_size(self):
        self._resolve("EURUSD", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])
        text = tracker.format_analytics()
        self.assertIn("1 resolved", text)
        self.assertIn("noise", text)

    def test_the_breakdown_sorts_by_net_result(self):
        self._resolve("AAA", "bullish", 1.00, 0.99, 1.02, [1.00, 0.98])      # -0.01
        self._resolve("BBB", "bullish", 1.00, 0.99, 1.02, [1.00, 1.03])      # +0.02
        rows = tracker.analytics()["by_symbol"]
        self.assertEqual([r["symbol"] for r in rows], ["BBB", "AAA"])


if __name__ == "__main__":
    unittest.main()

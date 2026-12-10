"""The analytics action: reachable by name, honest about an empty sample."""
from __future__ import annotations

import pathlib
import tempfile
import unittest

from actions import market_plan_status as mps
from trading import tracker


def _bars(closes):
    return [{"time": 1_700_000_000 + i * 3600, "open": c, "high": c, "low": c,
             "close": c, "volume": 1} for i, c in enumerate(closes)]


class MarketAnalyticsToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        tracker._PATH = self._path
        self.tmp.cleanup()

    def test_the_tool_is_declared_with_a_handler(self):
        decls = {d["name"]: d for d in (mps.TOOL_ANALYTICS,)}
        self.assertIn("market_analytics", decls)
        self.assertTrue(callable(decls["market_analytics"]["handler"]))

    def test_an_empty_history_is_not_an_expectancy(self):
        text = mps.market_analytics({})
        self.assertIn("no expectancy", text.casefold())
        self.assertNotIn("Profit factor", text)

    def test_it_reports_the_resolved_sample(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.99, "target": 1.02})
        tracker.update_tracked({"EURUSD": _bars([1.00, 1.03])})
        text = mps.market_analytics({})
        self.assertIn("1 resolved", text)
        self.assertIn("Expectancy +0.02", text)
        self.assertIn("noise", text)

    def test_it_reaches_the_ui(self):
        seen = {}
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.99, "target": 1.02})
        tracker.update_tracked({"EURUSD": _bars([1.00, 0.98])})
        player = type("P", (), {"show_content": lambda s, t, x: seen.setdefault("panel", x),
                                "write_log": lambda s, m: None})()
        mps.market_analytics({}, player=player)
        self.assertIn("1 resolved", seen["panel"])


if __name__ == "__main__":
    unittest.main()

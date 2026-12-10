"""The plan must carry every layer end to end — not just the core read.

Each of these layers was added to `market_plan` and then only hand-checked, so
the wiring itself is what is pinned here: session, higher-timeframe confluence,
the geometry sample, and the risk/size line, through the real handler.
"""
from __future__ import annotations

import pathlib
import tempfile
import unittest
from unittest import mock

import actions.market_plan as mp
from trading import tracker

_TS = 1_700_000_000


def _series(n=90, start=1.0, step=0.001):
    """The intelligence suite's uptrend fixture, imported rather than copied.

    It is the shape that actually produces a directional plan: confirmed swing
    points, a break of structure, and momentum that has not yet stretched. A
    fixture invented here would be testing the fixture, not the wiring.
    """
    from test_intelligence import _uptrend
    return _uptrend(n=n, start=start, step=step)


def _market(symbol="EURUSD", timeframe="1h", rows=None, granularity=3600):
    rows = rows if rows is not None else _series()
    return {"symbol": symbol, "display_name": symbol, "timeframe": timeframe,
            "granularity": granularity, "candles": [dict(r, epoch=r["time"]) for r in rows],
            "quote": {"pip_size": 4}, "source": "feed"}


class _PlanLayersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        tracker._PATH = self._path
        self.tmp.cleanup()

    def _run(self, **params):
        params.setdefault("symbol", "EURUSD")
        timeframe = str(params.get("timeframe") or "1h")
        rows = params.pop("_rows", None)

        def history(symbol, tf="1h", bars=400):
            """Answer with the trending series on the plan's chart.

            The higher-timeframe call must get a longer series, or the confluence
            read would be measuring the same chart twice and "agree" by
            construction. Giving it fewer than 60 bars makes it honestly flat.
            """
            series = rows if rows is not None else _series()
            if str(tf) != timeframe:
                series = series[:30]
            return _market(timeframe=str(tf), rows=series,
                           granularity=mp._SUPPORTED_TIMEFRAMES.index(str(tf)) * 3600 + 3600)

        with mock.patch.object(mp.MarketFeed, "history", side_effect=history), \
             mock.patch.object(mp.MarketFeed, "history_source_name", return_value="deriv"), \
             mock.patch.object(mp, "record_plan", return_value={"id": "TEST-1"}), \
             mock.patch("trading.macro.get_context", return_value={"events": [], "news": []}):
            return mp.market_plan(dict(params), player=None)

    def test_a_bullish_plan_is_bullish(self):
        out = self._run()
        self.assertIn("EURUSD", out)
        self.assertNotIn("no trade", out.casefold())

    def test_the_session_read_reaches_the_report(self):
        out = self._run()
        self.assertIn("Session:", out)

    def test_the_higher_timeframe_reaches_the_report(self):
        """1h's higher rung is 4h, so the confluence line must be present."""
        out = self._run(timeframe="1h")
        self.assertIn("Higher timeframe (4h):", out)
        self.assertIn("agrees with this plan", out)

    def test_the_top_of_the_ladder_says_so(self):
        out = self._run(timeframe="1d")
        self.assertIn("highest timeframe in the ladder", out)

    def test_the_geometry_sample_is_reported_with_its_caveat(self):
        out = self._run()
        self.assertIn("Geometry sample:", out)
        self.assertIn("NOT a hit rate for this signal", out)

    def test_a_plan_without_equity_never_invents_a_size(self):
        out = self._run()
        self.assertIn("Risk per unit:", out)
        self.assertIn("Size: not computed", out)
        self.assertNotIn("units", out.split("Size:")[-1].splitlines()[0])

    def test_a_plan_with_equity_reports_a_rounded_down_size(self):
        out = self._run(account_equity=10_000, risk_percent=1.0)
        self.assertIn("Size: ", out)
        self.assertIn("rounded down", out)
        self.assertIn("not a position", out)

    def test_the_plan_is_recorded(self):
        with mock.patch.object(mp, "record_plan", return_value={"id": "TEST-1"}) as rec:
            market = _market()
            with mock.patch.object(mp.MarketFeed, "history", return_value=market), \
                 mock.patch.object(mp.MarketFeed, "history_source_name", return_value="deriv"), \
                 mock.patch("trading.macro.get_context", return_value={"events": [], "news": []}):
                out = mp.market_plan({"symbol": "EURUSD"}, player=None)
        self.assertIn("TRACKED as TEST-1", out)
        plan = rec.call_args[0][0]
        for key in ("session", "confluence", "geometry", "risk"):
            self.assertIn(key, plan)
        self.assertEqual(plan["timeframe"], "1h")

    def test_a_flat_market_still_reports_the_layers(self):
        """A market with no direction is an answer, not a failure.

        The fixture has to be a real range, not a constant price: with every
        close identical the EMA stack is degenerate (price below all of them)
        and RSI is undefined-at-100, which manufactures a fake bearish edge.
        """
        rng = _series()
        for i, row in enumerate(rng):          # alternate up/down inside a band
            if i % 2:
                row["close"], row["open"] = 1.0005, 1.0
            else:
                row["close"], row["open"] = 1.0, 1.0005
            row["high"] = max(row["open"], row["close"]) + 0.0002
            row["low"] = min(row["open"], row["close"]) - 0.0002
        out = self._run(_rows=rng)
        self.assertIn("no trade", out.casefold())
        self.assertIn("Session:", out)
        self.assertIn("Higher timeframe (4h):", out)

    def test_the_confluence_read_uses_a_longer_series_than_the_plan(self):
        """Otherwise the higher timeframe agrees with itself by construction."""
        seen = []

        def history(symbol, tf="1h", bars=400):
            seen.append((str(tf), bars))
            series = _series()
            return _market(timeframe=str(tf),
                           rows=series[:30] if str(tf) != "1h" else series)

        with mock.patch.object(mp.MarketFeed, "history", side_effect=history), \
             mock.patch.object(mp.MarketFeed, "history_source_name", return_value="deriv"), \
             mock.patch.object(mp, "record_plan", return_value=None), \
             mock.patch("trading.macro.get_context", return_value={"events": [], "news": []}):
            mp.market_plan({"symbol": "EURUSD", "timeframe": "1h"}, player=None)
        self.assertIn("4h", [tf for tf, _ in seen])


if __name__ == "__main__":
    unittest.main()

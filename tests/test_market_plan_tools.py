import pathlib
import tempfile
import unittest
from unittest import mock

from actions import market_plan, market_plan_status, market_view
from tests.test_intelligence import _uptrend
from trading import tracker


def _market(rows=None, symbol="frxEURUSD", display="Euro / US Dollar"):
    rows = rows if rows is not None else _uptrend()
    return {"symbol": symbol, "display_name": display, "timeframe": "1h",
            "granularity": 3600, "source": "Deriv public market-data API",
            "candles": rows, "received_epoch": rows[-1]["time"] + 3600}


class MarketPlanToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        self.tmp.cleanup()
        tracker._PATH = None

    def test_plan_is_built_and_tracked(self):
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()):
            out = market_plan.market_plan({"symbol": "EURUSD"})
        self.assertIn("EURUSD", out)
        self.assertIn("TRACKED as", out)
        self.assertEqual(tracker.summary()["open"], 1)

    def test_missing_symbol_asks(self):
        out = market_plan.market_plan({})
        self.assertIn("which one", out.lower())

    def test_feed_failure_does_not_invent_a_plan(self):
        with mock.patch.object(market_plan.MarketFeed, "history", side_effect=OSError("offline")):
            out = market_plan.market_plan({"symbol": "EURUSD"})
        self.assertIn("could not be read", out)
        self.assertEqual(tracker.summary()["total"], 0)

    def test_too_few_candles_is_refused(self):
        rows = _uptrend()[:20]
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market(rows)):
            out = market_plan.market_plan({"symbol": "EURUSD"})
        self.assertIn("too few", out)

    def test_unsupported_timeframe_falls_back_to_1h(self):
        """The PLAN's chart falls back to 1h; the higher timeframe is a second call."""
        seen = []

        def fake_history(symbol, timeframe="1h", bars=200):
            seen.append(timeframe)
            return _market()

        with mock.patch.object(market_plan.MarketFeed, "history", side_effect=fake_history):
            out = market_plan.market_plan({"symbol": "EURUSD", "timeframe": "7m"})
        self.assertEqual(seen[0], "1h")
        self.assertIn("1h", out)

    def test_risk_reward_is_clamped_to_the_supported_range(self):
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()):
            market_plan.market_plan({"symbol": "EURUSD", "risk_reward": 99})
            market_plan.market_plan({"symbol": "EURUSD", "risk_reward": 0.1})
        plans = tracker.summary()["plans"]
        self.assertEqual(plans[0]["risk_reward"], 5.0)
        self.assertGreaterEqual(plans[1]["risk_reward"], 1.0)

    def test_report_states_the_layers_and_the_disclaimer(self):
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()):
            out = market_plan.market_plan({"symbol": "EURUSD"})
        self.assertIn("ICT structure", out)
        self.assertIn("not advice", out)
        self.assertIn("no order is placed", out.lower())

    def test_asking_for_tradingview_does_not_mislabel_deriv_candles(self):
        """TradingView has no account-free candle endpoint; the report must say so."""
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()):
            out = market_plan.market_plan({"symbol": "EURUSD", "source": "tradingview"})
        self.assertIn("Data: Euro / US Dollar · 1h ·", out)
        self.assertIn("Deriv public feed", out.split("Data:")[1].splitlines()[0])
        self.assertIn("not account-free historical candles", out)

    def test_player_receives_content_not_just_a_return_value(self):
        player = mock.Mock()
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()):
            market_plan.market_plan({"symbol": "EURUSD"}, player=player)
        player.show_content.assert_called_once()
        player.write_log.assert_called_once()


class MarketPlanStatusToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        self.tmp.cleanup()
        tracker._PATH = None

    def test_status_reports_an_empty_tracker_honestly(self):
        out = market_plan_status.market_plan_status({})
        self.assertIn("none have resolved", out)

    def test_status_grades_a_recorded_plan(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.9, "target": 1.2, "risk_reward": 2.0,
                             "reasons": [], "warnings": []})
        out = market_plan_status.market_plan_status({"symbols": ["EURUSD"]})
        self.assertIn("resolved", out)

    def test_clear_is_explicit(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.9, "target": 1.2, "reasons": [], "warnings": []})
        out = market_plan_status.market_plan_clear({})
        self.assertIn("Cleared 1", out)
        self.assertEqual(tracker.summary()["total"], 0)

    def test_status_never_raises_when_the_feed_is_down(self):
        with mock.patch.object(market_plan_status.MarketFeed, "history", side_effect=OSError("down")):
            out = market_plan_status.market_plan_status({"symbols": ["EURUSD"]})
        self.assertIn("none have resolved", out)


class MarketViewToolTests(unittest.TestCase):
    def test_missing_symbol_asks(self):
        self.assertIn("which currency pair", market_view.market_view({}))

    def test_reports_the_analysis(self):
        payload = {"symbol": "EURUSD", "interval": "1h", "as_of": "now",
                   "recommend": "BUY", "indicators": {"RSI": 55.0}}
        with mock.patch.object(market_view.MarketFeed, "analysis", return_value=payload):
            out = market_view.market_view({"symbol": "EURUSD"})
        self.assertIn("TRADINGVIEW", out)
        self.assertIn("buy", out.lower())

    def test_unavailable_feed_says_so(self):
        payload = {"source": "TradingView", "error": "offline"}
        with mock.patch.object(market_view.MarketFeed, "analysis", return_value=payload):
            out = market_view.market_view({"symbol": "EURUSD"})
        self.assertIn("offline", out)


if __name__ == "__main__":
    unittest.main()


class FundamentalLayerTests(unittest.TestCase):
    """The plan must carry official event risk when it is asked for."""

    def setUp(self):
        import pathlib
        import tempfile
        from trading import tracker
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        from trading import tracker
        tracker._PATH = self._path
        self.tmp.cleanup()

    def _context(self):
        return {"pair": "EURUSD", "events": [
            {"currency": "USD", "title": "FOMC rate decision",
             "priority": "high (JARVIS heuristic)",
             "starts_at_utc": "2026-12-15T18:00:00Z"}],
            "news": [], "warnings": [], "sources_ok": []}

    def test_the_plan_includes_event_risk_by_default(self):
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()), \
                mock.patch("trading.macro.get_context", return_value=self._context()):
            out = market_plan.market_plan({"symbol": "EURUSD"})
        self.assertIn("Fundamentals (official sources", out)
        self.assertIn("FOMC rate decision", out)
        self.assertIn("high-impact official event", out)

    def test_fundamentals_can_be_turned_off(self):
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()), \
                mock.patch("trading.macro.get_context",
                           side_effect=AssertionError("should not be called")):
            out = market_plan.market_plan({"symbol": "EURUSD", "include_fundamentals": False})
        self.assertNotIn("Fundamentals (official sources", out)

    def test_a_macro_failure_does_not_lose_the_plan(self):
        with mock.patch.object(market_plan.MarketFeed, "history", return_value=_market()), \
                mock.patch("trading.macro.get_context",
                           side_effect=OSError("network down")):
            out = market_plan.market_plan({"symbol": "EURUSD"})
        self.assertIn("bullish", out)
        self.assertIn("TRACKED", out, "a macro failure must not cost the plan its record")
        self.assertNotIn("Fundamentals (official sources", out)


class StatusRefreshTests(unittest.TestCase):
    """Asking how the calls did must grade them, not just count them."""

    def setUp(self):
        import pathlib
        import tempfile
        from trading import tracker
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"
        self.tracker = tracker

    def tearDown(self):
        self.tracker._PATH = self._path
        self.tmp.cleanup()

    def test_status_refreshes_every_open_plan_when_none_is_named(self):
        self.tracker.record_plan({"symbol": "frxEURUSD", "bias": "bullish",
                                  "entry": 1.00, "stop": 0.99, "target": 1.02})

        def fake_history(symbol, timeframe, bars):
            candles = []
            for i in range(10):
                close = 1.00 + i / 100.0
                candles.append({"open": close, "high": close, "low": close, "close": close})
            return {"symbol": "frxEURUSD", "candles": candles}

        with mock.patch.object(market_plan_status, "MarketFeed") as feed:
            feed.return_value.history.side_effect = fake_history
            out = market_plan_status.market_plan_status({})
        self.assertIn("PREDICTION TRACKER", out)
        self.assertIn("1 resolved", out)
        self.assertIn("Targets hit 1", out)

    def test_status_does_not_refresh_a_symbol_with_no_open_plan(self):
        def boom(symbol, timeframe, bars):
            raise AssertionError(f"unexpected fetch for {symbol}")

        with mock.patch.object(market_plan_status, "MarketFeed") as feed:
            feed.return_value.history.side_effect = boom
            out = market_plan_status.market_plan_status({})
        self.assertIn("none have resolved", out)

    def test_a_refresh_that_reads_nothing_says_the_numbers_are_stale(self):
        """A failed read must not be reported as a fresh verdict."""
        self.tracker.record_plan({"symbol": "EURUSD", "bias": "bullish",
                                  "entry": 1.00, "stop": 0.99, "target": 1.02})

        def boom(symbol, timeframe, bars):
            raise RuntimeError("feed down")

        with mock.patch.object(market_plan_status, "MarketFeed") as feed:
            feed.return_value.history.side_effect = boom
            out = market_plan_status.market_plan_status({"symbols": ["EURUSD"]})
        self.assertIn("nothing was re-graded", out)
        self.assertIn("last verified ones", out)


class IndexPlanTests(unittest.TestCase):
    """The DAX: no Deriv listing, and TradingView will not serve indices."""

    def setUp(self):
        import pathlib
        import tempfile
        from trading import tracker
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        from trading import tracker
        tracker._PATH = self._path
        self.tmp.cleanup()

    def _csv(self, n=90, start=19800.0, step=20.0):
        """An hourly stooq CSV with a real trend.

        Every row needs its own timestamp: a CSV with one date and no time gives
        all 90 candles the same epoch, and the structure detector then sees a
        market that never moved.
        """
        import datetime as _dt
        base = _dt.datetime(2026, 10, 1, 0, 0)
        rows, price = [], start
        for i in range(n):
            if i % 6 == 5:                       # the pullback bar
                open_, close = price, price - 2 * step
                high, low = open_ + 0.2 * step, close - 0.3 * step
            else:
                open_, close = price, price + step
                high, low = close + 0.3 * step, open_ - 0.2 * step
            stamp = base + _dt.timedelta(hours=i)
            rows.append(f"{stamp:%Y-%m-%d},{stamp:%H:%M},{open_:.1f},{high:.1f},"
                        f"{low:.1f},{close:.1f},1000")
            price = close
        return "Date,Time,Open,High,Low,Close,Volume\n" + "\n".join(rows)

    def test_a_dax_plan_is_built_from_the_index_source_and_labelled(self):
        from trading.market_data import MarketDataError

        def unresolvable(symbol, timeframe, bars):
            raise MarketDataError(f"could not resolve symbol {symbol}")

        # market_plan builds its own feed, so the fallback is exercised by
        # breaking the Deriv client it delegates to.
        with mock.patch("trading.market_data.DerivPublicData.candles",
                        side_effect=unresolvable), \
                mock.patch("trading.feed.StooqFeed._download", return_value=self._csv()):
            out = market_plan.market_plan({"symbol": "DAX", "include_fundamentals": False})
        self.assertIn("DAX", out)
        self.assertIn("stooq.com", out)
        self.assertIn("TRACKED", out)


class SentimentDisclosureTests(unittest.TestCase):
    """A missing sentiment layer must be declared, not left as a silence."""

    def setUp(self):
        import pathlib
        import tempfile
        from trading import tracker
        self.tmp = tempfile.TemporaryDirectory()
        self._path = tracker._PATH
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        from trading import tracker
        tracker._PATH = self._path
        self.tmp.cleanup()

    def test_a_plan_without_headlines_says_so(self):
        from trading.market_data import MarketDataError

        def unresolvable(symbol, timeframe, bars):
            raise MarketDataError(f"could not resolve symbol {symbol}")

        csv_text = IndexPlanTests._csv(None)
        with mock.patch("trading.market_data.DerivPublicData.candles",
                        side_effect=unresolvable), \
                mock.patch("trading.feed.StooqFeed._download", return_value=csv_text):
            out = market_plan.market_plan({"symbol": "DAX", "include_fundamentals": False})
        self.assertIn("Sentiment (1h): not read", out)
        self.assertIn("opt-in", out)

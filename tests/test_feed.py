import unittest
from unittest import mock

from trading import feed


class TradingViewFeedTests(unittest.TestCase):
    def test_analyse_uses_the_handler(self):
        summary = mock.Mock()
        summary.indicators = {"close": "1.1000", "RSI": "55.4", "EMA20": "1.0980"}
        summary.oscillators = {"RSI": "55.4"}
        summary.moving_averages = {"EMA20": "1.0980"}
        summary.summary = "BUY"
        summary.buy = 12
        summary.sell = 4
        summary.neutral = 5
        module = mock.Mock()
        module.TA_Handler.return_value.get_analysis.return_value = summary
        with mock.patch.object(feed.TradingViewFeed, "_import", return_value=module):
            out = feed.TradingViewFeed("1h").analyse("EURUSD")
        self.assertEqual(out["source"], "TradingView")
        self.assertEqual(out["last"], 1.1)
        self.assertEqual(out["recommend_text"], "BUY")
        self.assertEqual(out["interval"], "1h")
        self.assertEqual(module.TA_Handler.call_args.kwargs["symbol"], "EURUSD")

    def test_unsupported_symbol_is_refused_without_calling_the_network(self):
        with self.assertRaises(feed.FeedError):
            feed.TradingViewFeed().analyse("DOGEUSD")

    def test_missing_package_is_a_clear_error(self):
        with mock.patch.object(feed.TradingViewFeed, "_import", side_effect=feed.FeedError("not installed")):
            with self.assertRaises(feed.FeedError) as caught:
                feed.TradingViewFeed().analyse("EURUSD")
        self.assertIn("not installed", str(caught.exception))

    def test_network_failure_is_reported_not_swallowed(self):
        module = mock.Mock()
        module.TA_Handler.side_effect = OSError("network down")
        with mock.patch.object(feed.TradingViewFeed, "_import", return_value=module):
            with self.assertRaises(feed.FeedError):
                feed.TradingViewFeed().analyse("EURUSD")

    def test_summary_text_wins_over_counts(self):
        summary = mock.Mock()
        summary.indicators = {"close": 1.0}
        summary.oscillators = {}
        summary.moving_averages = {}
        summary.summary = "STRONG_SELL"
        summary.buy = 0
        summary.sell = 0
        summary.neutral = 0
        module = mock.Mock()
        module.TA_Handler.return_value.get_analysis.return_value = summary
        with mock.patch.object(feed.TradingViewFeed, "_import", return_value=module):
            out = feed.TradingViewFeed().analyse("GBPUSD")
        self.assertEqual(out["recommend"], "STRONG_SELL")

    def test_counts_become_a_score_when_no_text(self):
        summary = mock.Mock()
        summary.indicators = {"close": 1.0}
        summary.oscillators = {}
        summary.moving_averages = {}
        summary.summary = ""
        summary.buy = 10
        summary.sell = 5
        summary.neutral = 5
        module = mock.Mock()
        module.TA_Handler.return_value.get_analysis.return_value = summary
        with mock.patch.object(feed.TradingViewFeed, "_import", return_value=module):
            out = feed.TradingViewFeed().analyse("GBPUSD")
        self.assertAlmostEqual(out["recommend"], 0.25)

    def test_format_analysis_reads_like_a_screen_not_a_forecast(self):
        text = feed.format_analysis({"symbol": "EURUSD", "interval": "1h",
                                     "as_of": "now", "recommend": "BUY",
                                     "indicators": {"RSI": 55.0, "EMA20": 1.09}})
        self.assertIn("TRADINGVIEW", text)
        self.assertIn("buy", text.lower())
        self.assertIn("not a forecast", text)

    def test_format_analysis_surfaces_errors(self):
        text = feed.format_analysis({"source": "TradingView", "error": "offline"})
        self.assertIn("offline", text)

    def test_intervals_map_to_minutes(self):
        self.assertEqual(feed.TradingViewFeed("15m").interval, 15)
        self.assertEqual(feed.TradingViewFeed("4h").interval, 240)
        self.assertEqual(feed.TradingViewFeed("nonsense").interval, 60)

    def test_supports_history_is_false_and_is_labelled(self):
        self.assertFalse(feed.TradingViewFeed.supports_history)


class MarketFeedTests(unittest.TestCase):
    def test_history_always_comes_from_deriv(self):
        deriv = mock.Mock()
        deriv.candles.return_value = {"symbol": "frxEURUSD", "candles": []}
        market = feed.MarketFeed("tradingview")
        market._deriv = deriv
        market.history("EURUSD", "1h", 100)
        deriv.candles.assert_called_once()

    def test_quote_prefers_tradingview_when_asked(self):
        tv = mock.Mock()
        tv.analyse.return_value = {"symbol": "EURUSD", "last": 1.2345, "as_of": "t"}
        market = feed.MarketFeed("tradingview")
        market._tv = tv
        quote = market.quote("EURUSD")
        self.assertEqual(quote.source, "TradingView")
        self.assertEqual(quote.last, 1.2345)

    def test_analysis_never_raises(self):
        market = feed.MarketFeed("deriv")
        market._tv = mock.Mock()
        market._tv.analyse.side_effect = feed.FeedError("offline")
        market._deriv = mock.Mock()
        market._deriv.candles.side_effect = OSError("down")
        out = market.analysis("EURUSD")
        self.assertIn("error", out)

    def test_source_name(self):
        self.assertEqual(feed.MarketFeed("deriv").source_name(), "Deriv public feed")
        self.assertEqual(feed.MarketFeed("tradingview").source_name(), "TradingView")


if __name__ == "__main__":
    unittest.main()


class HistorySourceLabellingTests(unittest.TestCase):
    """A Deriv series must never be labelled TradingView."""

    def test_history_source_is_always_named_after_the_feed_that_served_it(self):
        market_feed = feed.MarketFeed("tradingview")
        self.assertEqual(market_feed.source_name(), "TradingView")
        self.assertEqual(market_feed.history_source_name(), "Deriv public feed")

    def test_asking_for_tradingview_history_still_says_where_it_came_from(self):
        market_feed = feed.MarketFeed("tradingview")
        market_feed._deriv_feed = lambda: _FakeDeriv()
        market = market_feed.history("EURUSD")
        self.assertTrue(market["candles"])
        self.assertEqual(market_feed.history_source_name(), "Deriv public feed")


class _FakeDeriv:
    def candles(self, symbol, timeframe, bars):
        return {"symbol": symbol, "candles": [{"epoch": 1, "close": 1.0}]}

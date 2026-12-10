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


_CSV_DAILY = """Date,Open,High,Low,Close,Volume
2026-12-07,19800.0,19950.0,19700.0,19900.0,1000
2026-12-08,19900.0,20100.0,19850.0,20050.0,1200
2026-12-09,20050.0,20200.0,19950.0,20150.0,1100
"""

_CSV_INTRADAY = """Date,Time,Open,High,Low,Close,Volume
2026-12-09,09:00,20050.0,20100.0,20000.0,20080.0,100
2026-12-09,10:00,20080.0,20200.0,20050.0,20150.0,110
"""


class StooqFeedTests(unittest.TestCase):
    """The DAX has no Deriv listing and TradingView will not serve indices."""

    def test_an_index_alias_resolves_to_a_stooq_symbol(self):
        self.assertEqual(feed.StooqFeed()._symbol("DAX")[0], "^dax")
        self.assertEqual(feed.StooqFeed()._symbol("GER30")[0], "^dax")

    def test_a_raw_stooq_symbol_is_passed_through(self):
        self.assertEqual(feed.StooqFeed()._symbol("^spx")[0], "^spx")

    def test_daily_rows_become_candles(self):
        market = feed.StooqFeed()._parse(_CSV_DAILY)
        self.assertEqual(len(market), 3)
        self.assertEqual(market[-1]["close"], 20150.0)
        self.assertEqual(market[-1]["high"], 20200.0)

    def test_intraday_rows_keep_their_time(self):
        rows = feed.StooqFeed()._parse(_CSV_INTRADAY)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["time"], rows[0]["epoch"])

    def test_an_unsupported_timeframe_is_refused(self):
        with self.assertRaises(feed.FeedError):
            feed.StooqFeed()._interval("4h")

    def test_an_empty_response_is_refused_rather_than_returned_as_data(self):
        with self.assertRaises(feed.FeedError):
            feed.StooqFeed()._parse("")
        with self.assertRaises(feed.FeedError):
            feed.StooqFeed()._parse("Date,Open,High,Low,Close\n")

    def test_a_network_failure_is_a_feed_error(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            with self.assertRaises(feed.FeedError):
                feed.StooqFeed()._download("^dax", "d")


class TradingViewPassThroughTests(unittest.TestCase):
    def test_a_known_pair_does_not_need_a_screener(self):
        with mock.patch.object(feed.TradingViewFeed, "_import") as importer:
            module = importer.return_value
            summary = module.TA_Handler.return_value.get_analysis.return_value
            summary.indicators = {"close": "1.1"}
            summary.oscillators = {}
            summary.moving_averages = {}
            summary.summary = "BUY"
            summary.buy = 5
            summary.sell = 1
            summary.neutral = 1
            feed.TradingViewFeed("1h").analyse("EURUSD")
        self.assertEqual(module.TA_Handler.call_args.kwargs["screener"], "forex")

    def test_an_unknown_pair_without_a_screener_is_refused(self):
        with self.assertRaises(feed.FeedError) as caught:
            feed.TradingViewFeed("1h").analyse("SOMETHINGELSE")
        self.assertIn("Indices are not served", str(caught.exception))

    def test_a_named_screener_and_exchange_are_forwarded(self):
        with mock.patch.object(feed.TradingViewFeed, "_import") as importer:
            module = importer.return_value
            summary = module.TA_Handler.return_value.get_analysis.return_value
            summary.indicators = {"close": "100"}
            summary.oscillators = {}
            summary.moving_averages = {}
            summary.summary = "BUY"
            summary.buy = 5
            summary.sell = 1
            summary.neutral = 1
            feed.TradingViewFeed("1h").analyse("TSLA", screener="america", exchange="NASDAQ")
        kwargs = module.TA_Handler.call_args.kwargs
        self.assertEqual(kwargs["screener"], "america")
        self.assertEqual(kwargs["exchange"], "NASDAQ")
        self.assertEqual(kwargs["symbol"], "TSLA")


class HistoryFallbackTests(unittest.TestCase):
    def test_an_unresolved_symbol_falls_through_to_stooq_and_is_labelled(self):
        market_feed = feed.MarketFeed()
        market_feed._deriv_feed = lambda: _UnresolvableDeriv()
        market_feed._stooq_feed = lambda: _FakeStooq()
        market = market_feed.history("DAX", "1d", 50)
        self.assertEqual(market["source"], "stooq")
        self.assertEqual(market_feed.history_source_name(), "stooq.com")

    def test_a_dead_feed_is_not_swallowed_by_the_fallback(self):
        """A network failure is Deriv's to report, not a reason to swap vendors."""
        market_feed = feed.MarketFeed()
        market_feed._deriv_feed = lambda: _BrokenDeriv()
        with self.assertRaises(Exception):
            market_feed.history("EURUSD", "1h", 50)


class _UnresolvableDeriv:
    def candles(self, symbol, timeframe, bars):
        from trading.market_data import MarketDataError
        raise MarketDataError("could not resolve symbol DAX")


class _BrokenDeriv:
    def candles(self, symbol, timeframe, bars):
        from trading.market_data import MarketDataError
        raise MarketDataError("Deriv did not respond (timeout)")


class _FakeStooq:
    def history(self, symbol, timeframe, bars):
        return {"symbol": "DAX", "source": "stooq",
                "candles": [{"time": 1, "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05}]}

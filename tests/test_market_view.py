"""The TradingView screen: a covered pair, an uncovered one, and a dead feed."""
from __future__ import annotations

import unittest
from unittest import mock

import actions.market_view as mv
from trading.feed import FeedError, format_analysis


def _analysis(symbol="EURUSD", recommend="BUY"):
    return {"source": "TradingView", "symbol": symbol, "interval": "1h",
            "as_of": "2026-12-10 12:00:00",
            "recommend": recommend,
            "indicators": {"RSI": "58.2", "MACD.macd": "0.0012"}}


class MarketViewTests(unittest.TestCase):
    def test_a_covered_pair_is_formatted(self):
        with mock.patch.object(mv.MarketFeed, "analysis", return_value=_analysis()):
            out = mv.market_view({"symbol": "EURUSD"})
        self.assertIn("TRADINGVIEW — EURUSD", out)
        self.assertIn("buy", out)
        self.assertIn("not a forecast", out)

    def test_a_symbol_without_a_screener_is_refused_not_crashed(self):
        """Indices are not served at all; the model must be told, not tracebacked."""
        with mock.patch.object(mv.MarketFeed, "analysis",
                               side_effect=FeedError("TradingView feed covers these pairs only: EURUSD")):
            out = mv.market_view({"symbol": "DAX"})
        self.assertIn("status=failed", out)
        self.assertIn("covers these pairs only", out)
        self.assertIn("This did NOT happen", out)

    def test_a_transport_failure_is_reported_as_a_failure(self):
        with mock.patch.object(mv.MarketFeed, "analysis",
                               side_effect=ConnectionError("SSL")):
            out = mv.market_view({"symbol": "EURUSD"})
        self.assertIn("status=failed", out)
        self.assertIn("could not be read", out)

    def test_no_symbol_asks_rather_than_guessing(self):
        self.assertIn("status=ask", mv.market_view({}))

    def test_a_slash_and_spaces_are_cleaned(self):
        seen = {}

        def analysis(symbol, *, screener="", exchange=""):
            seen["symbol"] = symbol
            return _analysis(symbol)

        with mock.patch.object(mv.MarketFeed, "analysis", side_effect=analysis):
            mv.market_view({"symbol": " eur/usd "})
        self.assertEqual(seen["symbol"], "EURUSD")

    def test_an_error_analysis_is_returned_verbatim(self):
        with mock.patch.object(mv.MarketFeed, "analysis",
                               return_value={"error": "no analysis", "source": "TradingView"}):
            self.assertIn("could not be read", mv.market_view({"symbol": "EURUSD"}))

    def test_format_analysis_handles_a_numeric_score(self):
        text = format_analysis(_analysis(recommend=0.62))
        self.assertIn("strong buy", text)
        self.assertIn("+0.62", text)

    def test_the_report_carries_its_caveat(self):
        with mock.patch.object(mv.MarketFeed, "analysis", return_value=_analysis()):
            self.assertIn("no orders", mv.market_view({"symbol": "EURUSD"}).casefold())


if __name__ == "__main__":
    unittest.main()

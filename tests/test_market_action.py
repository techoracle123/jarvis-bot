from __future__ import annotations

import time
import unittest
from unittest.mock import patch

from actions import trading_assistant
from providers.schema import CORE_TOOLS, budget
from trading.market_data import MarketDataError


class FakePlayer:
    def __init__(self):
        self.chart = None
        self.content = None
        self.events = []
    def show_market_chart(self, title, svg, report):
        self.chart = (title, svg, report)
        self.events.append("chart")
    def show_content(self, title, text):
        self.content = (title, text)
        self.events.append("content")
    def write_log(self, text):
        pass


def fixture_candles(frame_seconds: int, slope: float = 0.0001):
    now = int(time.time())
    base = now - 100 * frame_seconds
    rows = []
    for i in range(100):
        close = 1.08 + i * slope
        rows.append({"epoch": base + i * frame_seconds,
                     "open": close - abs(slope) / 3, "high": close + abs(slope) + .00002,
                     "low": close - abs(slope) - .00002, "close": close})
    return rows


class MarketActionTests(unittest.TestCase):
    @patch("actions.trading_assistant.DerivPublicData",
           side_effect=MarketDataError("Deriv market data needs an application ID."))
    def test_missing_deriv_app_id_returns_actionable_setup_not_symbol_retry(self, _provider):
        result = trading_assistant.market_assistant({"symbol": "EURUSD"})
        self.assertIn("status=failed", result)
        self.assertIn("config/trading.json", result)
        self.assertIn("not a trading-account token", result)
        self.assertIn("Do not suggest changing instruments", result)

    def test_local_small_model_budget_keeps_market_tool(self):
        declarations = [{"name": name, "description": "tool", "parameters": {"type": "OBJECT", "properties": {}}}
                        for name in CORE_TOOLS]
        declarations.append({"name": "some_extra", "description": "extra", "parameters": {"type": "OBJECT", "properties": {}}})
        selected = budget(declarations, max_tools=14, max_chars=10_000)
        selected_names = {item["name"] for item in selected}
        self.assertIn("market_assistant", selected_names)
        self.assertIn("weather_report", selected_names)
        self.assertIn("web_search", selected_names)

    @patch("actions.trading_assistant.write_chart")
    @patch("actions.trading_assistant.build_svg", return_value="<svg></svg>")
    @patch("actions.trading_assistant.get_context")
    @patch("actions.trading_assistant.DerivPublicData")
    def test_fx_chart_skips_slow_macro_sources_by_default(self, provider, get_macro_context, _svg, write_chart):
        rows = fixture_candles(3600)
        provider.return_value.candles.return_value = {
            "symbol": "frxEURUSD", "display_name": "EUR/USD", "timeframe": "1h",
            "granularity": 3600, "candles": rows, "received_epoch": time.time(),
            "quote": {"quote": rows[-1]["close"], "epoch": int(time.time()), "pip_size": 5},
            "source": "fixture"}
        from pathlib import Path
        write_chart.return_value = Path("chart.html")
        with patch("actions.trading_assistant.webbrowser.open", return_value=False):
            result = trading_assistant.market_assistant({"symbol": "EURUSD", "multi_timeframe": False})
        self.assertIn("EUR/USD", result)
        get_macro_context.assert_not_called()

    @patch("actions.trading_assistant.write_chart")
    @patch("actions.trading_assistant.build_svg", return_value="<svg></svg>")
    @patch("actions.trading_assistant.get_context", return_value={"events": [], "news": [], "sources_ok": [], "warnings": []})
    @patch("actions.trading_assistant.format_context", return_value="Official calendar has no matching event rows.")
    @patch("actions.trading_assistant.DerivPublicData")
    def test_fx_action_shows_in_app_chart_and_official_macro(self, provider, format_context, get_macro_context, _svg, write_chart):
        rows = fixture_candles(3600)
        data = {"symbol": "frxEURUSD", "display_name": "EUR/USD", "timeframe": "1h",
                "granularity": 3600, "candles": rows,
                "received_epoch": time.time(),
                "quote": {"quote": rows[-1]["close"], "epoch": int(time.time()), "pip_size": 5},
                "source": "fixture"}
        provider.return_value.candles.return_value = data
        write_chart.return_value = __import__("pathlib").Path("chart.html")
        player = FakePlayer()
        result = trading_assistant.market_assistant({"symbol": "EURUSD", "multi_timeframe": False,
                                                       "include_macro": True}, player=player)
        self.assertIn("official-macro-sources", result)
        self.assertIn("Chart opened in Adesuwa's market window", result)
        self.assertIsNotNone(player.chart)
        self.assertIn("Official calendar", player.content[1])
        self.assertTrue(player.chart[1].startswith("<svg"))
        get_macro_context.assert_called_once_with("frxEURUSD")

    @patch("actions.trading_assistant._higher_timeframe_summary")
    @patch("actions.trading_assistant.write_chart")
    @patch("actions.trading_assistant.build_svg", return_value="<svg></svg>")
    @patch("actions.trading_assistant.DerivPublicData")
    def test_chart_is_shown_before_optional_supplemental_analysis(self, provider, _svg, write_chart, mtf):
        rows = fixture_candles(3600)
        provider.return_value.candles.return_value = {
            "symbol": "R_100", "display_name": "Volatility 100 Index", "timeframe": "1h",
            "granularity": 3600, "candles": rows, "received_epoch": time.time(),
            "quote": {"quote": rows[-1]["close"], "epoch": int(time.time()), "pip_size": 2},
            "source": "fixture"}
        write_chart.return_value = __import__("pathlib").Path("chart.html")
        player = FakePlayer()
        def slow_enrichment(_provider, _market):
            self.assertIsNotNone(player.chart)
            return "Higher-timeframe fixture."
        mtf.side_effect = slow_enrichment
        trading_assistant.market_assistant({"symbol": "Volatility 100", "multi_timeframe": True}, player=player)
        self.assertEqual(player.events[0], "chart")
        self.assertIn("content", player.events)

    @patch("actions.trading_assistant.write_chart")
    @patch("actions.trading_assistant.build_svg", return_value="<svg></svg>")
    @patch("actions.trading_assistant.get_context")
    @patch("actions.trading_assistant.DerivPublicData")
    def test_non_fx_symbol_does_not_fetch_macro_context(self, provider, macro_context, _svg, write_chart):
        rows = fixture_candles(3600, slope=.1)
        provider.return_value.candles.return_value = {
            "symbol": "R_100", "display_name": "Volatility 100 Index", "timeframe": "1h",
            "granularity": 3600, "candles": rows, "received_epoch": time.time(),
            "quote": {"quote": rows[-1]["close"], "epoch": int(time.time()), "pip_size": 2},
            "source": "fixture"}
        write_chart.return_value = __import__("pathlib").Path("chart.html")
        result = trading_assistant.market_assistant({"symbol": "Volatility 100", "open_chart": False, "multi_timeframe": False})
        self.assertIn("synthetic index", result)
        macro_context.assert_not_called()

    def test_higher_timeframe_summary_uses_shared_read_only_symbol(self):
        class Provider:
            def __init__(self):
                self.calls = []
            def candles_resolved(self, symbol, display, timeframe, bars):
                self.calls.append((symbol, display, timeframe, bars))
                granularity = {"4h": 14400, "1d": 86400}[timeframe]
                rows = fixture_candles(granularity)
                return {"symbol": symbol, "display_name": display, "timeframe": timeframe,
                        "granularity": granularity, "candles": rows, "source": "fixture"}
        provider = Provider()
        base = {"symbol": "frxEURUSD", "display_name": "EUR/USD", "timeframe": "1h",
                "quote": {"quote": 1.09, "epoch": int(time.time()), "pip_size": 5}}
        summary = trading_assistant._higher_timeframe_summary(provider, base)
        self.assertIn("4h:", summary)
        self.assertIn("1d:", summary)
        self.assertEqual({call[2] for call in provider.calls}, {"4h", "1d"})


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import asyncio
import json
import sys
import time
import unittest
from types import SimpleNamespace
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
    def test_live_tick_updates_current_ohlc_without_filling_gaps(self):
        from actions.trading_assistant import _merge_tick_candle
        original = [{"epoch": 3600, "open": 1.0, "high": 1.1, "low": .9, "close": 1.0}]
        updated = _merge_tick_candle(original, 3610, 1.05, 3600)
        self.assertEqual(updated[-1], {"epoch": 3600, "open": 1.0,
                                       "high": 1.1, "low": .9, "close": 1.05})
        self.assertEqual(original[-1]["close"], 1.0)
        next_bar = _merge_tick_candle(updated, 10810, 1.2, 3600)
        self.assertEqual(len(next_bar), 2)  # no synthetic candles for the gap
        self.assertEqual(next_bar[-1], {"epoch": 10800, "open": 1.2,
                                        "high": 1.2, "low": 1.2, "close": 1.2})
        self.assertEqual(original[-1]["close"], 1.0)  # input history is not mutated

    @patch("actions.trading_assistant.DerivPublicData",
           side_effect=MarketDataError("Could not reach public market data."))
    def test_public_market_data_failure_is_not_misreported_as_missing_app_id(self, _provider):
        result = trading_assistant.market_assistant({"symbol": "EURUSD"})
        self.assertIn("status=failed", result)
        self.assertIn("Could not reach public market data", result)
        self.assertNotIn("App ID", result)

    def test_every_live_action_survives_a_tight_budget(self):
        """Discovery is the source of truth, not a hand-written list.

        `CORE_TOOLS` was maintained by hand, so tools added by later commits
        (dev_agent, market_plan_status, routines, desktop_control, …) were all
        quietly demoted to "extra" and a small local engine dropped them under a
        tight budget — with nothing in the test suite to notice. This reads the
        registry the app actually builds and asserts nothing live is outside the
        list.
        """
        from pathlib import Path

        from core.action_loader import discover_actions

        live = set(discover_actions(Path("actions")).names())
        self.assertTrue(live)
        missing = sorted(n for n in live if n not in CORE_TOOLS)
        self.assertEqual(missing, [], "live actions missing from CORE_TOOLS")

    def test_local_small_model_budget_keeps_market_tool(self):
        """The load-bearing tools survive a budget tight enough to cut.

        The order inside CORE_TOOLS is the priority order, so a cap that bites
        keeps the first `cap` entries. This asserts the tools the assistant
        cannot work without are inside the first fourteen rather than merely
        present somewhere in the list.
        """
        declarations = [{"name": name, "description": "tool", "parameters": {"type": "OBJECT", "properties": {}}}
                        for name in CORE_TOOLS]
        declarations.append({"name": "some_extra", "description": "extra", "parameters": {"type": "OBJECT", "properties": {}}})
        selected = budget(declarations, max_tools=14, max_chars=10_000)
        selected_names = {item["name"] for item in selected}
        for name in ("web_search", "dev_agent", "market_assistant", "market_plan",
                     "trading_mode", "strategy_backtest", "paper_trading",
                     "quant_tutor", "market_plan_status", "reminder"):
            with self.subTest(tool=name):
                self.assertIn(name, selected_names)
        # The priority order is real: entries past the cap are dropped, so a
        # tool at the end of the list genuinely costs something.
        self.assertNotIn("close_camera", selected_names)
        self.assertNotIn("music_player", selected_names)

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

    def test_live_updates_require_a_secure_public_endpoint_and_stop_cleanly(self):
        class Provider:
            ws_url = "wss://api.derivws.com/trading/v1/options/ws/public"

        class Watcher:
            def __init__(self, provider, market, supplemental, player):
                self.stopped = False
            def start(self):
                pass
            def stop(self):
                self.stopped = True

        player = FakePlayer()
        with patch.object(trading_assistant, "_LiveQuoteWatcher", Watcher):
            self.assertFalse(trading_assistant._start_live_updates(
                type("Unconfigured", (), {"ws_url": "http://insecure.example/ws"})(), {}, "", player))
            self.assertTrue(trading_assistant._start_live_updates(
                Provider(), {"symbol": "frxEURUSD"}, "snapshot", player))
            active = trading_assistant._LIVE_WATCHER
            self.assertIsInstance(active, Watcher)
            trading_assistant.stop_live_updates()
            self.assertTrue(active.stopped)
            self.assertIsNone(trading_assistant._LIVE_WATCHER)

    def test_live_ticks_update_quote_and_forming_candle_without_mutating_history(self):
        now = int(time.time())
        rows = fixture_candles(3600)
        market = {
            "symbol": "frxEURUSD", "display_name": "EUR/USD", "timeframe": "1h",
            "granularity": 3600, "candles": rows, "received_epoch": time.time(),
            "quote": {"quote": rows[-1]["close"], "epoch": now, "pip_size": 5},
            "source": "fixture",
        }
        player = FakePlayer()

        class Socket:
            def __init__(self):
                self.sent = []
            async def __aenter__(self):
                return self
            async def __aexit__(self, *_args):
                return False
            async def send(self, payload):
                self.sent.append(json.loads(payload))
            async def recv(self):
                watcher._stop.set()
                return json.dumps({"tick": {"quote": 1.23456, "epoch": now, "pip_size": 5}})

        socket = Socket()
        fake_ws = SimpleNamespace(connect=lambda *_args, **_kwargs: socket)
        watcher = trading_assistant._LiveQuoteWatcher(
            SimpleNamespace(ws_url="wss://api.derivws.com/trading/v1/options/ws/public"),
            market, "supplemental", player)
        captured = []
        with patch.dict(sys.modules, {"websockets": fake_ws}), \
             patch.object(trading_assistant, "build_svg", side_effect=lambda result: captured.append(result) or "<svg/>"):
            asyncio.run(watcher._listen_once())

        self.assertEqual(socket.sent[0]["ticks"], "frxEURUSD")
        self.assertEqual(captured[0]["current_quote"], 1.23456)
        self.assertEqual(len(captured[0]["candles"]), len(market["candles"]) + 1)
        self.assertEqual(captured[0]["candles"][-1]["close"], 1.23456)
        self.assertEqual(market["candles"], rows)  # source snapshot remains immutable
        self.assertIn("current candle OHLC update", player.chart[2])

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

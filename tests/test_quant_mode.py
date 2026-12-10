import threading
import unittest
from unittest.mock import patch

from actions import trading_mode
from tests.test_intelligence import _chop, _downtrend, _uptrend
from trading import quant_mode


class _Provider:
    def active_symbols(self):
        return [
            {"symbol": "frxEURUSD", "display_name": "EUR/USD", "symbol_type": "forex"},
            {"symbol": "R_100", "display_name": "Volatility 100 Index", "symbol_type": "synthetic_index"},
            {"symbol": "AAPL", "display_name": "Apple Inc", "symbol_type": "stock"},
            {"symbol": "UNKNOWN", "display_name": "Unknown market"},
        ]

    def candles(self, symbol, timeframe, bars):
        self.assertions.append((symbol, timeframe, bars))
        return {"symbol": symbol}

    def __init__(self):
        self.assertions = []


class QuantModeTests(unittest.TestCase):
    def test_classifies_only_forex_and_synthetics(self):
        self.assertEqual(quant_mode.classify_deriv_symbol({"symbol": "frxEURUSD"}), "forex")
        self.assertEqual(quant_mode.classify_deriv_symbol({"symbol_type": "synthetic_index"}), "synthetic")
        self.assertIsNone(quant_mode.classify_deriv_symbol({"symbol_type": "stock"}))
        self.assertIsNone(quant_mode.classify_deriv_symbol({"symbol": "UNKNOWN"}))

    @patch("trading.quant_mode.analyze", side_effect=[
        {"technical_bias": "bullish structure", "rsi14": 57, "quote_fresh": True, "last_candle_utc": "time"},
        {"technical_bias": "mixed / range-bound or insufficient trend evidence", "rsi14": 49, "quote_fresh": False, "last_candle_utc": "time"},
    ])
    def test_scans_all_catalogued_forex_and_synthetics_but_not_stocks(self, _analyze):
        provider = _Provider()
        results, total, failed, relations = quant_mode._scan_once(provider, threading.Event())
        self.assertEqual(total, 2)
        self.assertEqual(failed, 0)
        self.assertEqual({row["kind"] for row in results}, {"forex", "synthetic"})
        self.assertEqual({row["symbol"] for row in results}, {"frxEURUSD", "R_100"})
        self.assertTrue(all(call[1:] == ("1h", 120) for call in provider.assertions))

    def test_dashboard_is_read_only_and_warns_stocks_are_not_included(self):
        results = [{"symbol": "frxEURUSD", "name": "EUR/USD", "kind": "forex",
                    "bias": "bullish structure", "rsi": 55, "quote_fresh": True}]
        text, voice, signature = quant_mode._render_dashboard(results, 1, 0, 15)
        self.assertIn("READ-ONLY", text)
        self.assertIn("Stocks are not included", text)
        self.assertIn("not a prediction", text)
        self.assertIn("bullish structure", voice)
        self.assertEqual(signature[0], 1)

    def test_dashboard_reports_no_direction_rather_than_forcing_one(self):
        results = [{"symbol": "frxEURUSD", "name": "EUR/USD", "kind": "forex",
                    "bias": "bullish structure", "rsi": 55, "quote_fresh": True,
                    "_candles": []}]
        text, voice, _signature = quant_mode._render_dashboard(results, 1, 0, 15)
        self.assertIn("DIRECTIONAL READ: none", text)
        self.assertIn("mixed, which is a real result", text)
        self.assertIn("No instrument had enough agreeing layers", voice)
        self.assertIn("flat answer is the honest one", voice)

    def test_dashboard_speaks_the_strongest_read_with_its_geometry(self):
        results = [{"symbol": "frxEURUSD", "name": "EUR/USD", "kind": "forex",
                    "bias": "bullish structure", "rsi": 55, "quote_fresh": True,
                    "_candles": _uptrend()}]
        text, voice, signature = quant_mode._render_dashboard(results, 1, 0, 15)
        self.assertIn("DIRECTIONAL READS (1 instrument", text)
        self.assertIn("My strongest read is frxEURUSD", voice)
        self.assertIn("not a promise", voice)
        # The signature must change with the call, or the monitor would not
        # notice the read had changed and would stay silent about it.
        self.assertIsNotNone(signature[-1])
        self.assertEqual(signature[-1][1], "bullish")

    def test_dashboard_groups_failure_reasons_instead_of_just_counting(self):
        results = [
            {"symbol": "a", "name": "A", "kind": "forex", "bias": "bullish structure",
             "error": "MarketDataError", "error_detail": "Deriv did not respond"},
            {"symbol": "b", "name": "B", "kind": "forex", "bias": "bullish structure",
             "error": "MarketDataError", "error_detail": "Deriv did not respond"},
            {"symbol": "c", "name": "C", "kind": "synthetic", "bias": "bearish structure",
             "error": "ValueError", "error_detail": "Invalid granularity"},
        ]
        text, _voice, _signature = quant_mode._render_dashboard(results, 3, 3, 15)
        self.assertIn("Failures: 2 × MarketDataError — Deriv did not respond", text)
        self.assertIn("1 × ValueError — Invalid granularity", text)

    def test_ranked_plans_are_strongest_first(self):
        results = [
            {"symbol": "weak", "name": "Weak", "kind": "forex", "_candles": _chop()},
            {"symbol": "strong", "name": "Strong", "kind": "forex", "_candles": _downtrend()},
            {"symbol": "mid", "name": "Mid", "kind": "forex", "_candles": _uptrend()},
        ]
        ranked = quant_mode._ranked_plans(results)
        self.assertEqual([p["symbol"] for p in ranked], ["strong", "mid"])
        self.assertEqual(quant_mode._ranked_plans(results, limit=1)[0]["symbol"], "strong")

    def test_scan_interval_is_bounded(self):
        self.assertEqual(quant_mode._clamp_interval("1"), 5)
        self.assertEqual(quant_mode._clamp_interval("999"), 60)
        self.assertEqual(quant_mode._clamp_interval("bad"), 15)

    @patch("actions.trading_mode.start_monitor", return_value=(True, "started"))
    def test_start_operation_routes_to_continuous_monitor(self, start):
        self.assertEqual(trading_mode.trading_mode({"operation": "start"}), "started")
        start.assert_called_once()

    @patch("actions.trading_mode.stop_monitor", return_value=(True, "stopping"))
    def test_stop_operation_routes_to_monitor_stop(self, stop):
        self.assertEqual(trading_mode.trading_mode({"operation": "stop"}), "stopping")
        stop.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()


class ScanRecordingTests(unittest.TestCase):
    """A scan that is not recorded cannot be checked later."""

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

    def _results(self):
        candles = _uptrend()
        return [{"symbol": "frxEURUSD", "name": "EUR/USD", "kind": "forex",
                 "bias": "bullish structure", "rsi": 55, "quote_fresh": True,
                 "_candles": candles}]

    def test_the_scan_records_its_directional_reads(self):
        recorded = quant_mode.record_scan_plans(quant_mode._ranked_plans(self._results()))
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0]["symbol"], "frxEURUSD")
        self.assertEqual(recorded[0]["status"], "open")

    def test_a_second_scan_does_not_duplicate_the_same_call(self):
        plans = quant_mode._ranked_plans(self._results())
        self.assertEqual(len(quant_mode.record_scan_plans(plans)), 1)
        self.assertEqual(quant_mode.record_scan_plans(plans), [])
        self.assertEqual(self.tracker.summary()["open"], 1)

    def test_a_flat_scan_records_nothing(self):
        results = [{"symbol": "frxEURUSD", "name": "EUR/USD", "kind": "forex",
                    "bias": "mixed / range-bound", "_candles": _chop()}]
        self.assertEqual(quant_mode.record_scan_plans(quant_mode._ranked_plans(results)), [])

    def test_the_dashboard_reports_what_was_tracked(self):
        plans = quant_mode._ranked_plans(self._results())
        recorded = quant_mode.record_scan_plans(plans)
        text, voice, _signature = quant_mode._render_dashboard(
            self._results(), 1, 0, 15, plans=plans, recorded=recorded)
        self.assertIn("TRACKED 1 new call(s)", text)
        self.assertIn("EURUSD bullish", text)
        self.assertIn("prediction tracker", voice)

    def test_the_dashboard_says_when_nothing_new_was_tracked(self):
        plans = quant_mode._ranked_plans(self._results())
        quant_mode.record_scan_plans(plans)
        text, _voice, _signature = quant_mode._render_dashboard(
            self._results(), 1, 0, 15, plans=plans, recorded=[])
        self.assertIn("no new directional call this scan", text)

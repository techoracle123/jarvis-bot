import threading
import unittest
from unittest.mock import patch

from actions import trading_mode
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

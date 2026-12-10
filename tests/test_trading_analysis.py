from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trading.analysis import analyze, format_report
from trading.chart import build_svg, write_chart
from trading.market_data import DEFAULT_WS_URL, DerivPublicData, MarketDataError, timeframe_seconds


def candles(n: int = 100, slope: float = 0.0001) -> list[dict]:
    rows = []
    for i in range(n):
        close = 1.08 + i * slope
        rows.append({
            "epoch": 1_700_000_000 + i * 3600,
            "open": close - slope / 3,
            "high": close + abs(slope) * 0.7 + 0.00002,
            "low": close - abs(slope) * 0.7 - 0.00002,
            "close": close,
        })
    return rows


class AnalysisTests(unittest.TestCase):
    def test_uptrend_produces_conditional_scenario_without_probability(self):
        rows = candles()
        result = analyze({
            "symbol": "frxEURUSD", "display_name": "EUR/USD", "timeframe": "1h",
            "granularity": 3600, "received_epoch": rows[-1]["epoch"] + 500,
            "quote": {"quote": rows[-1]["close"] + 0.00001, "epoch": rows[-1]["epoch"] + 500},
            "source": "test feed", "candles": rows,
        })
        self.assertTrue(result["forming_candle_excluded"])
        self.assertEqual(result["candle_count"], len(rows) - 1)
        self.assertIsNotNone(result["scenario"])
        self.assertGreater(result["scenario"].target, result["latest_close"])
        self.assertLess(result["scenario"].invalidation, result["latest_close"])
        report = format_report(result)
        self.assertIn("not calibrated probabilities", report)
        self.assertIn("Current Deriv quote", report)
        self.assertNotIn("% likely", report)

    def test_flat_market_emits_no_target(self):
        rows = []
        for i in range(100):
            rows.append({"epoch": 1_700_000_000 + i * 3600,
                         "open": 1.08, "high": 1.081, "low": 1.079, "close": 1.08})
        result = analyze({"symbol": "frxEURUSD", "timeframe": "1h", "candles": rows,
                          "received_epoch": rows[-1]["epoch"] + 3600,
                          "quote": {"quote": 1.08, "epoch": rows[-1]["epoch"] + 3600},
                          "granularity": 3600, "source": "test"})
        self.assertIsNone(result["scenario"])
        self.assertIn("No target", format_report(result))

    def test_chart_is_self_contained_svg_with_scenario_lines(self):
        rows = candles()
        result = analyze({"symbol": "frxEURUSD", "display_name": "EUR/USD <test>",
                          "timeframe": "1h", "candles": rows, "source": "test",
                          "received_epoch": rows[-1]["epoch"] + 3600,
                          "quote": {"quote": rows[-1]["close"], "epoch": rows[-1]["epoch"] + 3600},
                          "granularity": 3600})
        svg = build_svg(result)
        self.assertIn("<svg", svg)
        self.assertIn("scenario target", svg)
        self.assertIn("SMA 20", svg)
        self.assertIn("live quote", svg)
        self.assertIn("data-price-min", svg)
        self.assertIn("data-time-start", svg)
        self.assertIn("PATTERN", svg)
        self.assertIn("&lt;test&gt;", svg)
        self.assertIn("Experimental 3-bar projection", format_report(result))
        with tempfile.TemporaryDirectory() as tmp:
            path = write_chart(result, Path(tmp))
            self.assertTrue(path.is_file())
            self.assertIn("Read-only chart", path.read_text(encoding="utf-8"))

    def test_timeframe_is_allowlisted(self):
        self.assertEqual(timeframe_seconds("15m"), 900)
        with self.assertRaises(MarketDataError):
            timeframe_seconds("2m")


class PublicDataTests(unittest.TestCase):
    def test_public_endpoint_defaults_without_app_id(self):
        with patch.dict("os.environ", {}, clear=True):
            client = DerivPublicData()
        self.assertEqual(client.ws_url, DEFAULT_WS_URL)
        self.assertEqual(client.ws_url, "wss://api.derivws.com/trading/v1/options/ws/public")

    @patch("trading.market_data._run_request")
    def test_candle_client_only_requests_public_market_data(self, request):
        rows = candles(70)
        request.side_effect = [
            {"msg_type": "active_symbols", "req_id": 1,
             "active_symbols": [{"underlying_symbol": "frxEURUSD", "underlying_symbol_name": "EUR/USD"}]},
            {"msg_type": "candles", "req_id": 2,
             "candles": [{k: row[k] for k in ("epoch", "open", "high", "low", "close")} for row in rows]},
            {"msg_type": "tick", "req_id": 3,
             "tick": {"symbol": "frxEURUSD", "quote": 1.091, "epoch": rows[-1]["epoch"], "pip_size": 5}},
        ]
        result = DerivPublicData().candles("EURUSD", "1h")
        self.assertEqual(result["symbol"], "frxEURUSD")
        self.assertEqual(result["quote"]["quote"], 1.091)
        payloads = [call.args[0] for call in request.call_args_list]
        self.assertEqual(payloads[0].keys(), {"active_symbols", "req_id"})
        self.assertTrue(all(call.args[1] == DEFAULT_WS_URL for call in request.call_args_list))
        self.assertEqual({frozenset(payload.keys()) for payload in payloads[1:]}, {
            frozenset({"ticks_history", "adjust_start_time", "count", "end", "start", "style", "granularity", "req_id"}),
            frozenset({"ticks", "req_id"}),
        })
        self.assertTrue(all("authorize" not in payload for payload in payloads))


if __name__ == "__main__":
    unittest.main()

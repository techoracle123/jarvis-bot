"""A dead quote must not discard good history.

The screenshot that prompted this: a scan reported "completed 41 · failed 40"
out of 81 instruments. The candles for those 40 were fine; their `ticks` request
failed, and `candles()` let that exception take the whole row down.
"""
from __future__ import annotations

import unittest
from unittest import mock

from trading.market_data import DerivPublicData, MarketDataError


def _market():
    return {
        "symbol": "frxEURUSD", "display_name": "Euro / US Dollar",
        "timeframe": "1h", "granularity": 3600,
        "candles": [{"epoch": 1, "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.05}],
    }


class MarketDataResilienceTests(unittest.TestCase):
    def _provider(self) -> DerivPublicData:
        provider = DerivPublicData()
        provider.resolve_symbol = mock.Mock(return_value=("frxEURUSD", "Euro / US Dollar"))
        return provider

    def test_a_failing_quote_keeps_the_candles(self):
        provider = self._provider()
        provider.candles_resolved = mock.Mock(return_value=_market())
        provider.quote = mock.Mock(side_effect=MarketDataError("Deriv returned no current quote"))
        market = provider.candles("EURUSD")
        self.assertEqual(len(market["candles"]), 1)
        self.assertEqual(market["quote"], {})
        self.assertEqual(market["quote_error"], "MarketDataError")

    def test_a_working_quote_is_still_attached(self):
        provider = self._provider()
        provider.candles_resolved = mock.Mock(return_value=_market())
        provider.quote = mock.Mock(return_value={"quote": 1.05, "epoch": 2, "pip_size": 5})
        market = provider.candles("EURUSD")
        self.assertEqual(market["quote"]["quote"], 1.05)
        self.assertNotIn("quote_error", market)

    def test_a_failing_candles_request_still_raises(self):
        """History is the essential read; without it there is nothing to analyse."""
        provider = self._provider()
        provider.candles_resolved = mock.Mock(side_effect=MarketDataError("no candles"))
        provider.quote = mock.Mock(return_value={"quote": 1.05})
        with self.assertRaises(MarketDataError):
            provider.candles("EURUSD")

    def test_analysis_tolerates_a_missing_quote(self):
        """The analyzer must not KeyError on a row whose quote never arrived."""
        from trading.analysis import analyze
        market = _market()
        market["candles"] = [
            {"epoch": i, "open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0 + i / 100}
            for i in range(1, 8)
        ]
        market["received_epoch"] = 10_000.0
        market["quote"] = {}
        result = analyze(market, include_quant_model=False)
        self.assertFalse(result["quote_fresh"])
        self.assertIsNone(result["current_quote"])


if __name__ == "__main__":
    unittest.main()

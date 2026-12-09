import unittest

from trading.backtest import backtest, strategy_rules


def _candles(closes, opens=None):
    opens = opens or closes
    return [
        {"epoch": i * 3600, "open": float(opens[i]), "high": max(float(opens[i]), float(close)) + .1,
         "low": min(float(opens[i]), float(close)) - .1, "close": float(close)}
        for i, close in enumerate(closes)
    ]


class StrategyBacktestTests(unittest.TestCase):
    def test_sma_crossover_executes_next_open_without_lookahead(self):
        closes = [10] * 10 + [9, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26]
        opens = list(closes)
        opens[11] = 8.25
        result = backtest(_candles(closes, opens), "sma_crossover", {
            "fast_period": 2, "slow_period": 3, "direction": "both"})
        self.assertGreaterEqual(result["trade_count"], 1)
        first = result["trades"][0]
        # The down-cross is seen at bar 10 close; execution happens at bar 11 open.
        self.assertEqual(first["entry_epoch"], 11 * 3600)
        self.assertEqual(first["entry_price"], 8.25)
        self.assertFalse(result["costs_included"])
        self.assertIn("next candle open", result["rules"])

    def test_rsi_reversal_on_flat_sample_does_not_invent_trades(self):
        result = backtest(_candles([1.0] * 80), "rsi_reversal", {})
        self.assertEqual(result["trade_count"], 0)
        self.assertIsNone(result["win_rate_pct"])
        self.assertEqual(result["total_return_pct"], 0)

    def test_breakout_uses_prior_candles_and_next_open(self):
        closes = [10.0] * 30 + [12.0, 13.0, 14.0, 9.0, 8.0, 7.0]
        opens = list(closes)
        opens[31] = 12.5
        result = backtest(_candles(closes, opens), "breakout", {
            "lookback": 5, "direction": "long_only"})
        self.assertGreaterEqual(result["trade_count"], 1)
        self.assertEqual(result["trades"][0]["entry_epoch"], 31 * 3600)
        self.assertEqual(result["trades"][0]["entry_price"], 12.5)

    def test_cost_estimates_reduce_net_return_but_preserve_gross_result(self):
        closes = [10] * 10 + [9, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26]
        candles = _candles(closes)
        gross = backtest(candles, "sma_crossover", {"fast_period": 2, "slow_period": 3, "direction": "long_only"})
        net = backtest(candles, "sma_crossover", {"fast_period": 2, "slow_period": 3,
                                                    "direction": "long_only", "spread_bps": 5,
                                                    "commission_bps": 2, "slippage_bps": 1})
        self.assertTrue(net["costs_included"])
        self.assertGreater(gross["gross_return_pct"], net["total_return_pct"])
        self.assertEqual(net["cost_assumptions_bps_per_side"]["spread_bps"], 5.0)

    def test_unknown_or_ambiguous_templates_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported strategy"):
            strategy_rules("ema_cross", {})
        with self.assertRaisesRegex(ValueError, "SMA periods"):
            strategy_rules("sma_crossover", {"fast_period": 50, "slow_period": 20})

    def test_requires_a_minimum_historical_sample(self):
        with self.assertRaisesRegex(ValueError, "At least 30"):
            backtest(_candles([1.0] * 20), "sma_crossover", {})


if __name__ == "__main__":
    unittest.main()

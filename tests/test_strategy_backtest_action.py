import time
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import strategy_backtest
from trading.chart import build_backtest_svg


class _Player:
    def __init__(self):
        self.content = None
        self.logs = []

    def show_content(self, title, report):
        self.content = (title, report)

    def write_log(self, text):
        self.logs.append(text)


class _Provider:
    def __init__(self, kind="forex"):
        self.kind = kind
        self.candles_requested = None
        self.rows = [{"epoch": 1, "open": 1.0, "high": 1.1, "low": .9, "close": 1.0} for _ in range(80)]

    def resolve_symbol(self, requested):
        return ("frxEURUSD", "EUR/USD") if self.kind == "forex" else ("AAPL", "Apple Inc")

    def active_symbols(self):
        if self.kind == "forex":
            return [{"symbol": "frxEURUSD", "display_name": "EUR/USD", "symbol_type": "forex"}]
        return [{"symbol": "AAPL", "display_name": "Apple Inc", "symbol_type": "stock"}]

    def candles_resolved(self, symbol, display, timeframe, bars):
        self.candles_requested = (symbol, display, timeframe, bars)
        return {"symbol": symbol, "display_name": display, "timeframe": timeframe,
                "granularity": 3600, "candles": self.rows, "source": "Deriv public candles"}


class StrategyBacktestActionTests(unittest.TestCase):
    def test_missing_instrument_asks_instead_of_guessing(self):
        result = strategy_backtest.strategy_backtest({"strategy_type": "sma_crossover"})
        self.assertIn("status=ask", result)
        self.assertIn("instrument", result)

    def test_invalid_or_unsupported_rule_asks_without_network_access(self):
        with patch("actions.strategy_backtest.DerivPublicData") as provider:
            result = strategy_backtest.strategy_backtest({"symbol": "EURUSD", "strategy_type": "ema_cross"})
        self.assertIn("status=ask", result)
        provider.assert_not_called()

    def test_stocks_are_rejected_by_the_deriv_fx_synthetic_backtester(self):
        with patch("actions.strategy_backtest.DerivPublicData", return_value=_Provider(kind="stock")):
            result = strategy_backtest.strategy_backtest({"symbol": "AAPL", "strategy_type": "sma_crossover"})
        self.assertIn("status=failed", result)
        self.assertIn("not identified as Forex or a synthetic index", result)

    def test_playback_chart_marks_simulated_entry_and_exit(self):
        candles = [{"epoch": i * 60, "open": 1.0, "high": 1.1, "low": .9, "close": 1.0} for i in range(4)]
        svg = build_backtest_svg({"symbol": "frxEURUSD", "display_name": "EUR/USD",
                                  "timeframe": "1m", "candles": candles}, [{
            "side": "long", "entry_epoch": 60, "exit_epoch": 120,
            "entry_price": 1.01, "exit_price": 1.02,
        }])
        self.assertIn("Backtest playback", svg)
        self.assertIn(">L<", svg)
        self.assertIn(">×<", svg)

    def test_report_discloses_gross_cost_exclusions_and_shows_dashboard(self):
        provider = _Provider()
        player = _Player()
        with patch("actions.strategy_backtest.DerivPublicData", return_value=provider), \
             patch("actions.strategy_backtest.save_research_card", return_value=Path("fixture-card.json")):
            result = strategy_backtest.strategy_backtest({
                "symbol": "EURUSD", "strategy_type": "sma_crossover", "fast_period": 2,
                "slow_period": 5, "timeframe": "1h", "bars": 80,
            }, player=player)
        self.assertIn("Interpreted rules", result)
        self.assertIn("COSTS NOT INCLUDED", result)
        self.assertIn("Gross return:", result)
        self.assertEqual(provider.candles_requested, ("frxEURUSD", "EUR/USD", "1h", 80))
        self.assertEqual(player.content[0], "BACKTEST — EUR/USD")
        self.assertIn("no trades were placed", player.logs[0])


if __name__ == "__main__":
    unittest.main()

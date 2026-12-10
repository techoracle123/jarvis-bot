import unittest
from unittest.mock import patch

from actions import paper_trading
from trading.paper import PaperMonitor


class PaperTradingTests(unittest.TestCase):
    def test_missing_symbol_asks_without_starting(self):
        with patch("actions.paper_trading.start_paper") as start:
            result = paper_trading.paper_trading({"operation": "start", "strategy_type": "sma_crossover"})
        self.assertIn("status=ask", result)
        start.assert_not_called()

    @patch("actions.paper_trading.start_paper", return_value=(True, "started"))
    def test_start_routes_to_public_paper_shadow(self, start):
        result = paper_trading.paper_trading({"operation": "start", "symbol": "EURUSD",
                                              "strategy_type": "sma_crossover"})
        self.assertEqual(result, "started")
        start.assert_called_once()

    @patch("actions.paper_trading.paper_status", return_value="active")
    def test_status_operation_returns_shadow_status(self, status):
        self.assertEqual(paper_trading.paper_trading({"operation": "status"}), "active")
        status.assert_called_once_with()

    @patch("actions.paper_trading.recent_paper_session", return_value="latest session")
    def test_history_reads_latest_saved_paper_session(self, history):
        self.assertEqual(paper_trading.paper_trading({"operation": "history"}), "latest session")
        history.assert_called_once_with()

    def test_completed_candles_exclude_forming_latest_bar(self):
        rows = [{"epoch": 1}, {"epoch": 2}]
        market = {"candles": rows, "granularity": 10**12}
        result = PaperMonitor._completed(market)
        self.assertEqual(result, rows[:1])


if __name__ == "__main__":
    unittest.main()

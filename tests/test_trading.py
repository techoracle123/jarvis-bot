import tempfile
import unittest
from pathlib import Path

from jarvis_bot.core.trading import (
    DISCLAIMER,
    BacktestEngine,
    CostModel,
    CsvBarSource,
    MovingAverageCross,
    NetworkBarSource,
    PaperJournal,
    SyntheticBarSource,
    TradingReadOnlyError,
)


class CostModelTests(unittest.TestCase):
    def test_charge(self):
        c = CostModel(commission_bps=5, slippage_bps=2, spread_bps=1)
        # per side = 5 + 2 + 0.5 = 7.5 bps
        self.assertAlmostEqual(c.charge(10_000.0), 7.5)
        self.assertAlmostEqual(c.round_trip(10_000.0), 15.0)

    def test_zero_notional(self):
        self.assertEqual(CostModel().charge(0.0), 0.0)


class BacktestTests(unittest.TestCase):
    def setUp(self):
        self.bars = SyntheticBarSource(n=240, seed=7).load()

    def test_backtest_runs(self):
        engine = BacktestEngine(costs=CostModel(), initial_equity=10_000)
        result = engine.run(self.bars, MovingAverageCross(10, 30), symbol="TEST")
        self.assertEqual(result.bars, len(self.bars))
        self.assertEqual(len(result.equity), len(self.bars))
        self.assertIsNotNone(result.metrics.sharpe)
        self.assertGreaterEqual(result.metrics.max_drawdown, 0.0)
        self.assertGreater(result.metrics.total_costs, 0.0)
        self.assertIn("not investment advice", result.format_report())

    def test_costs_reduce_return(self):
        no_cost = BacktestEngine(costs=CostModel(0, 0, 0)).run(
            self.bars, MovingAverageCross(10, 30)
        )
        with_cost = BacktestEngine(costs=CostModel(5, 2, 1)).run(
            self.bars, MovingAverageCross(10, 30)
        )
        self.assertGreater(no_cost.metrics.total_costs, with_cost.metrics.total_costs * -1)
        self.assertGreater(no_cost.metrics.total_return, with_cost.metrics.total_return - 1e-9)

    def test_benchmark_present(self):
        result = BacktestEngine().run(self.bars, MovingAverageCross(10, 30))
        self.assertAlmostEqual(
            result.metrics.benchmark_return,
            result.benchmark_equity[-1] / 10_000.0 - 1.0,
            places=9,
        )

    def test_alpha_is_difference(self):
        result = BacktestEngine().run(self.bars, MovingAverageCross(10, 30))
        self.assertAlmostEqual(
            result.metrics.alpha,
            result.metrics.total_return - result.metrics.benchmark_return,
            places=12,
        )

    def test_too_few_bars(self):
        with self.assertRaises(ValueError):
            BacktestEngine().run(self.bars[:1], MovingAverageCross(2, 3))

    def test_invalid_windows(self):
        with self.assertRaises(ValueError):
            MovingAverageCross(30, 10)

    def test_no_lookahead_first_trade_after_first_bar(self):
        result = BacktestEngine().run(self.bars, MovingAverageCross(2, 3))
        if result.trades:
            self.assertGreater(result.trades[0].entry_time, self.bars[0].timestamp)

    def test_drawdown_bounded(self):
        result = BacktestEngine().run(self.bars, MovingAverageCross(5, 20))
        self.assertLessEqual(result.metrics.max_drawdown, 1.0)

    def test_disclaimer_in_summary(self):
        result = BacktestEngine().run(self.bars, MovingAverageCross(5, 20))
        self.assertEqual(result.disclaimer, DISCLAIMER)
        self.assertIn("guarantee", result.summary()["disclaimer"])


class CsvSourceTests(unittest.TestCase):
    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bars.csv"
            p.write_text(
                "timestamp,open,high,low,close,volume\n"
                "1,10,11,9,10.5,100\n"
                "2,10.5,12,10,11.5,200\n"
            )
            bars = CsvBarSource(p).load()
        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[1].close, 11.5)

    def test_bad_row(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bars.csv"
            p.write_text("timestamp,open,high,low,close,volume\n1,10,11,9,xx,1\n")
            with self.assertRaises(ValueError):
                CsvBarSource(p).load()


class PaperJournalTests(unittest.TestCase):
    def test_open_close(self):
        j = PaperJournal(costs=CostModel(5, 2, 1))
        t = j.open("BTC-USD", "long", 1.0, 100.0, "test")
        self.assertEqual(t.status, "open")
        closed = j.close(t.id, 110.0)
        self.assertEqual(closed.status, "closed")
        self.assertGreater(closed.pnl, 0.0)
        self.assertGreater(closed.costs, 0.0)

    def test_short(self):
        j = PaperJournal(costs=CostModel(0, 0, 0))
        t = j.open("BTC-USD", "short", 1.0, 100.0)
        closed = j.close(t.id, 90.0)
        self.assertGreater(closed.pnl, 0.0)

    def test_summary(self):
        j = PaperJournal(costs=CostModel(0, 0, 0))
        t = j.open("BTC-USD", "long", 1.0, 100.0)
        j.close(t.id, 110.0)
        s = j.summary()
        self.assertEqual(s["closed"], 1)
        self.assertEqual(s["wins"], 1)
        self.assertGreater(s["total_pnl"], 0.0)

    def test_invalid_side(self):
        j = PaperJournal()
        with self.assertRaises(ValueError):
            j.open("X", "sideways", 1.0, 1.0)

    def test_place_order_impossible(self):
        j = PaperJournal()
        with self.assertRaises(TradingReadOnlyError):
            j.place_order("BTC-USD", "buy", 1.0, 100.0)

    def test_review(self):
        j = PaperJournal()
        t = j.open("X", "long", 1.0, 1.0)
        j.review(t.id, "good entry", "A")
        self.assertIn("[A]", t.review)


class NetworkSourceTests(unittest.TestCase):
    def test_refuses(self):
        with self.assertRaises(TradingReadOnlyError):
            NetworkBarSource().load()


if __name__ == "__main__":
    unittest.main()

import unittest

from trading import intelligence as ti


_TS = 1_700_000_000


def _uptrend(n=90, start=1.0000, step=0.0010):
    """Higher highs and higher lows: five up bars then one pullback.

    A perfectly monotonic series has no swing points at all, so the structure
    detector would correctly say "undetermined". Real trends pull back.
    """
    rows, price = [], start
    for i in range(n):
        if i % 6 == 5:                       # the pullback bar
            open_ = price
            close = price - 2 * step
            high = open_ + 0.2 * step
            low = close - 0.3 * step
        else:
            open_ = price
            close = price + step
            high = close + 0.3 * step
            low = open_ - 0.2 * step
        rows.append({"time": _TS + i * 3600, "open": open_,
                     "high": high, "low": low, "close": close, "volume": 100 + i})
        price = close
    return rows


def _downtrend(n=90, start=1.1000, step=0.0010):
    rows, price = [], start
    for i in range(n):
        if i % 6 == 5:                       # the relief rally
            open_ = price
            close = price + 2 * step
            high = close + 0.3 * step
            low = open_ - 0.2 * step
        else:
            open_ = price
            close = price - step
            high = open_ + 0.2 * step
            low = close - 0.3 * step
        rows.append({"time": _TS + i * 3600, "open": open_,
                     "high": high, "low": low, "close": close, "volume": 100 + i})
        price = close
    return rows


def _chop(n=90):
    rows, price = [], 1.0000
    for i in range(n):
        close = price + (0.0040 if i % 4 < 2 else -0.0040)
        rows.append({"time": _TS + i * 3600, "open": price,
                     "high": max(price, close) + 0.0020,
                     "low": min(price, close) - 0.0020,
                     "close": close, "volume": 100})
        price = close
    return rows


class IndicatorTests(unittest.TestCase):
    def test_norm_candles_drops_unusable_rows(self):
        rows = [{"open": 1, "high": 2, "low": 0.5, "close": 1.5},
                {"open": 1, "high": 1, "low": 2, "close": 1},   # high < low
                {"open": "x", "high": 2, "low": 0.5, "close": 1.5},
                {"close": 1.0}]                                  # missing fields
        self.assertEqual(len(ti.norm_candles(rows)), 1)

    def test_sma_and_ema(self):
        self.assertAlmostEqual(ti.sma([1, 2, 3, 4], 4), 2.5)
        self.assertIsNone(ti.sma([1, 2], 5))
        series = ti.ema([1, 2, 3, 4], 3)
        self.assertEqual(len(series), 4)
        self.assertGreater(series[-1], series[0])

    def test_rsi_extremes(self):
        up = ti.rsi([1 + i * 0.1 for i in range(20)], 14)
        down = ti.rsi([20 - i * 0.1 for i in range(20)], 14)
        self.assertGreater(up, 80)
        self.assertLess(down, 20)

    def test_atr_positive(self):
        self.assertGreater(ti.atr(ti.norm_candles(_uptrend()), 14), 0)

    def test_macd_returns_a_histogram(self):
        out = ti.macd([1 + i * 0.05 for i in range(60)])
        self.assertIsNotNone(out["histogram"])
        self.assertGreater(out["histogram"], 0)


class StructureTests(unittest.TestCase):
    def test_uptrend_is_bullish(self):
        plan_candles = ti.norm_candles(_uptrend())
        structure = ti.market_structure(plan_candles)
        self.assertEqual(structure["bias"], "bullish")

    def test_downtrend_is_bearish(self):
        structure = ti.market_structure(ti.norm_candles(_downtrend()))
        self.assertEqual(structure["bias"], "bearish")

    def test_chop_is_a_range(self):
        structure = ti.market_structure(ti.norm_candles(_chop()))
        self.assertEqual(structure["bias"], "range")


class ConceptTests(unittest.TestCase):
    def test_order_block_found_before_a_strong_move(self):
        rows = ti.norm_candles(_uptrend())
        # Inject a down candle followed by two strong up candles.
        rows[-3] = dict(rows[-3], open=1.2000, close=1.1900, high=1.2050, low=1.1850)
        rows[-2] = dict(rows[-2], open=1.1900, close=1.2500, high=1.2550, low=1.1880)
        rows[-1] = dict(rows[-1], open=1.2500, close=1.3100, high=1.3150, low=1.2480)
        blocks = ti.order_blocks(rows)
        self.assertTrue(any(b["kind"] == "bull" for b in blocks))

    def test_fair_value_gap_detected(self):
        rows = ti.norm_candles(_uptrend())
        rows[-2] = dict(rows[-2], low=1.5000, high=1.5010)
        rows[-3] = dict(rows[-3], high=1.4000)
        gaps = ti.fair_value_gaps(rows)
        self.assertTrue(any(g["kind"] == "bull" for g in gaps))

    def test_liquidity_pool_clusters_equal_lows(self):
        # Two distinct low levels, each touched repeatedly.
        rows = []
        for i in range(40):
            low = 1.0040 if i % 5 == 0 else 1.0000
            rows.append({"time": _TS + i * 3600, "open": low + 0.0020,
                         "high": low + 0.0080, "low": low,
                         "close": low + 0.0050, "volume": 100})
        pools = ti.liquidity_pools(ti.norm_candles(rows))
        self.assertTrue(any(p["side"] == "low" and p["touches"] >= 2 for p in pools))

    def test_premium_and_discount(self):
        up = ti.norm_candles(_uptrend())
        pd = ti.premium_discount(up)
        self.assertEqual(pd["position"], "premium")
        down = ti.norm_candles(_downtrend())
        self.assertEqual(ti.premium_discount(down)["position"], "discount")


class FlowTests(unittest.TestCase):
    def test_up_candles_show_buyers_pressing(self):
        flow = ti.order_flow(ti.norm_candles(_uptrend(30)))
        self.assertEqual(flow["aggression"], "buyers pressing")
        self.assertGreater(flow["delta_total"], 0)

    def test_down_candles_show_sellers_pressing(self):
        flow = ti.order_flow(ti.norm_candles(_downtrend(30)))
        self.assertEqual(flow["aggression"], "sellers pressing")

    def test_flow_declares_itself_a_proxy(self):
        flow = ti.order_flow(ti.norm_candles(_uptrend(30)))
        self.assertIn("proxy", flow["note"])


class SentimentTests(unittest.TestCase):
    def test_bull_and_bear_keywords(self):
        self.assertEqual(ti.sentiment_from_headlines(["Euro surges to a record high"])["label"], "bullish")
        self.assertEqual(ti.sentiment_from_headlines(["Markets plunge on recession fear"])["label"], "bearish")

    def test_empty_headlines_are_neutral_not_invented(self):
        out = ti.sentiment_from_headlines([])
        self.assertIsNone(out["score"])
        self.assertEqual(out["label"], "no headlines")


class PlanTests(unittest.TestCase):
    def test_uptrend_produces_a_bullish_plan_with_geometry(self):
        plan = ti.build_trade_plan("EURUSD", ti.norm_candles(_uptrend()))
        self.assertEqual(plan["bias"], "bullish")
        self.assertEqual(plan["conviction"] in {"low", "moderate", "high"}, True)
        self.assertIsNotNone(plan["entry"])
        self.assertIsNotNone(plan["stop"])
        self.assertIsNotNone(plan["target"])
        self.assertGreater(plan["target"], plan["entry"])
        self.assertLess(plan["stop"], plan["entry"])
        self.assertGreaterEqual(plan["risk_reward"], 1.0)
        self.assertTrue(plan["reasons"])

    def test_chop_produces_no_trade_rather_than_a_random_one(self):
        plan = ti.build_trade_plan("EURUSD", ti.norm_candles(_chop()))
        self.assertIn(plan["bias"], {"neutral", "undetermined"})
        self.assertTrue(plan["warnings"])

    def test_plan_reports_a_stop_and_target_for_a_downtrend(self):
        plan = ti.build_trade_plan("EURUSD", ti.norm_candles(_downtrend()))
        self.assertEqual(plan["bias"], "bearish")
        self.assertLess(plan["target"], plan["entry"])
        self.assertGreater(plan["stop"], plan["entry"])

    def test_too_few_candles_is_refused(self):
        plan = ti.build_trade_plan("EURUSD", ti.norm_candles(_uptrend(10)))
        self.assertEqual(plan["bias"], "undetermined")
        self.assertTrue(plan["warnings"])

    def test_format_plan_never_raises_and_states_the_disclaimer(self):
        for rows in (_uptrend(), _downtrend(), _chop(), _uptrend(5)):
            text = ti.format_plan(ti.build_trade_plan("EURUSD", ti.norm_candles(rows)))
            self.assertIsInstance(text, str)
            self.assertTrue(text.strip())
        plan = ti.build_trade_plan("EURUSD", ti.norm_candles(_uptrend()))
        if plan["bias"] in {"bullish", "bearish"}:
            self.assertIn("not financial advice", ti.format_plan(plan))


if __name__ == "__main__":
    unittest.main()

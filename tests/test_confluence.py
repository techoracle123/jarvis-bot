"""The reads a single chart cannot give: higher timeframe, session, geometry."""
from __future__ import annotations

import unittest

from trading import confluence as cf
from trading.intelligence import build_trade_plan

_TS = 1_700_000_000


def _series(n=120, start=1.0, step=0.001):
    """Five up bars then one pullback — identical to the intelligence fixture.

    The wick shape is not decoration: the structure detector reads it, and a
    symmetric ±0.4×step wick leaves the last bar as a breakdown that breaks the
    swing order, so the read comes back 'mixed' instead of trending.
    """
    rows, price = [], start
    for i in range(n):
        if i % 6 == 5:                       # the pullback bar
            open_, close = price, price - 2 * step
            high, low = open_ + 0.2 * step, close - 0.3 * step
        else:
            open_, close = price, price + step
            high, low = close + 0.3 * step, open_ - 0.2 * step
        rows.append({"time": _TS + i * 3600, "open": open_, "high": high,
                     "low": low, "close": close, "volume": 100})
        price = close
    return rows


def _utc_epoch(year, month, day, hour, minute=0) -> int:
    import datetime as _dt
    return int(_dt.datetime(year, month, day, hour, minute, tzinfo=_dt.UTC).timestamp())


class HigherTimeframeTests(unittest.TestCase):
    def test_the_ladder_steps_up_one_rung(self):
        self.assertEqual(cf.higher_timeframe("1m"), "5m")
        self.assertEqual(cf.higher_timeframe("30m"), "1h")
        self.assertEqual(cf.higher_timeframe("4h"), "1d")

    def test_the_top_of_the_ladder_has_no_higher_rung(self):
        self.assertEqual(cf.higher_timeframe("1d"), "")

    def test_an_unknown_timeframe_is_not_guessed(self):
        self.assertEqual(cf.higher_timeframe("7m"), "")
        self.assertEqual(cf.higher_timeframe(""), "")


class HtfReadTests(unittest.TestCase):
    def test_a_trending_higher_timeframe_reads_as_trending(self):
        read = cf.htf_read(_series(step=0.004), timeframe="4h")
        self.assertEqual(read["bias"], "bullish")

    def test_too_few_candles_is_unknown_not_a_guess(self):
        read = cf.htf_read(_series(n=10))
        self.assertEqual(read["bias"], "unknown")
        self.assertIsNone(read["agrees"])
        self.assertIn("not enough", read["reason"])

    def test_a_broken_feed_is_unknown_with_the_reason(self):
        # norm_candles on garbage must not raise out of the read.
        read = cf.htf_read([{"time": "nope"}])
        self.assertEqual(read["bias"], "unknown")


class ConfluenceTests(unittest.TestCase):
    def setUp(self):
        self.plan = build_trade_plan("EURUSD", _series())
        self.assertEqual(self.plan["bias"], "bullish")

    def test_agreement_is_reported(self):
        out = cf.confluence(self.plan, _series(step=0.004), timeframe="4h")
        self.assertTrue(out["agrees"])
        self.assertIsNone(out["cap"])
        self.assertIn("also bullish", out["note"])

    def test_a_flat_higher_timeframe_is_neither_confirmation_nor_veto(self):
        """'Unknown' must not be reported as agreement."""
        out = cf.confluence(self.plan, _series(step=0.0000001), timeframe="4h")
        if out["bias"] in ("bullish", "bearish"):
            self.assertIsNotNone(out["agrees"])
        else:
            self.assertIsNone(out["agrees"])
            self.assertIn("neither confirms nor vetoes", out["note"])

    def test_a_disagreeing_higher_timeframe_caps_conviction(self):
        """An opposing trend must not be invented here; build one directly."""
        bearish = dict(self.plan, bias="bearish")
        out = cf.confluence(bearish, _series(step=0.004), timeframe="4h")
        self.assertFalse(out["agrees"])
        self.assertEqual(out["cap"], cf.CAP_ON_DISAGREEMENT)
        self.assertIn("lower-edge trade", out["note"])

    def test_describe_confluence_never_claims_a_missing_read(self):
        line = cf.describe_confluence({"timeframe": "4h", "agrees": None,
                                       "note": "higher timeframe was flat"})
        self.assertIn("higher timeframe was flat", line)
        self.assertNotIn("agrees", line)

    def test_an_unread_higher_timeframe_is_not_printed_as_none(self):
        line = cf.describe_confluence({"timeframe": "4h", "bias": None, "agrees": None,
                                       "note": "flat"})
        self.assertNotIn("None", line)
        self.assertIn("unread", line)


class SessionTests(unittest.TestCase):
    def test_a_session_is_named(self):
        rows = _series(n=30)
        rows[-1] = dict(rows[-1], time=_utc_epoch(2023, 11, 16, 8))
        self.assertEqual(cf.session_read(rows)["session"], "london")

    def test_the_late_session_is_flagged_as_thin(self):
        rows = _series(n=30)
        rows[-1] = dict(rows[-1], time=_utc_epoch(2023, 11, 16, 19))
        read = cf.session_read(rows)
        self.assertEqual(read["session"], "late")
        self.assertTrue(read["thin"])
        self.assertIn("thinner liquidity", read["note"])

    def test_the_new_york_overlap_is_not_thin(self):
        rows = _series(n=30)
        rows[-1] = dict(rows[-1], time=_utc_epoch(2023, 11, 16, 13))
        read = cf.session_read(rows)
        self.assertEqual(read["session"], "new york")
        self.assertFalse(read["thin"])

    def test_the_asia_session_is_thin_too(self):
        rows = _series(n=30)
        rows[-1] = dict(rows[-1], time=_utc_epoch(2023, 11, 16, 2))
        self.assertEqual(cf.session_read(rows)["session"], "asia")

    def test_empty_candles_are_not_a_crash(self):
        self.assertEqual(cf.session_read([])["session"], "unknown")


class GeometryBacktestTests(unittest.TestCase):
    def test_a_trend_reaches_the_target_first(self):
        out = cf.geometry_backtest(_series(), 2.0, direction="bullish")
        self.assertGreater(out["samples"], 50)
        self.assertEqual(out["stop_first"], 0)
        self.assertEqual(out["rate"], 1.0)

    def test_a_choppy_series_is_not_a_sure_thing(self):
        """A pure sine-ish range must produce stops as well as targets."""
        rows = []
        price = 1.0
        for i in range(200):
            close = 1.0 + 0.004 * (1 if i % 20 < 10 else -1)
            rows.append({"time": _TS + i * 3600, "open": price, "high": close + 0.002,
                         "low": close - 0.002, "close": close, "volume": 10})
            price = close
        out = cf.geometry_backtest(rows, 2.0, direction="bullish")
        self.assertGreater(out["stop_first"], 0)
        self.assertLess(out["rate"], 1.0)

    def test_bearish_geometry_is_measured_downward(self):
        rows = [dict(r, close=2.0 - (r["close"] - 1.0),
                     high=2.0 - (r["low"] - 1.0), low=2.0 - (r["high"] - 1.0),
                     open=2.0 - (r["open"] - 1.0)) for r in _series()]
        out = cf.geometry_backtest(rows, 2.0, direction="bearish")
        self.assertGreater(out["samples"], 50)
        self.assertEqual(out["stop_first"], 0)

    def test_too_few_candles_refuses_rather_than_returning_a_rate(self):
        out = cf.geometry_backtest(_series(n=10), 2.0)
        self.assertEqual(out["samples"], 0)
        self.assertIsNone(out["rate"])

    def test_an_unmeasurable_sample_is_not_reported_as_zero_percent(self):
        """Zero samples means "not measured", never a 0% success rate."""
        out = cf.geometry_backtest(_series(n=10), 2.0)
        self.assertIn("no sample", out["note"])
        self.assertEqual(out["samples"], 0)

    def test_a_flat_series_has_no_stop_distance_to_sample(self):
        rows = _series(n=90)
        for row in rows:
            row["high"] = row["low"] = row["open"] = row["close"] = 1.0
        out = cf.geometry_backtest(rows, 2.0)
        self.assertEqual(out["samples"], 0)
        self.assertIsNone(out["rate"])

    def test_the_note_never_claims_a_hit_rate_for_the_signal(self):
        out = cf.geometry_backtest(_series(), 2.0)
        self.assertIn("NOT a hit rate", out["note"])


if __name__ == "__main__":
    unittest.main()

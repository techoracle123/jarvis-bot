import json
import os
import pathlib
import tempfile
import unittest

from trading import tracker


# Bar ranges are ±0.003, not ±0.02. `_resolve` grades a stop from the bar's LOW
# and a target from its HIGH, so a ±0.02 range around a 1.00 open puts the first
# bar's low through a 0.99 stop and the plan is honestly a loss before it has
# gone anywhere. These fixtures describe a path that actually reaches its target.
_RANGE = 0.003


def _rising(start=1.00, step=0.01, n=40):
    return [{"time": 1_700_000_000 + i, "open": start + i * step,
             "high": start + i * step + _RANGE, "low": start + i * step - _RANGE,
             "close": start + (i + 1) * step, "volume": 10} for i in range(n)]


def _falling(start=1.00, step=0.01, n=40):
    """Closes begin at `start` and fall 0.01 per bar."""
    return [{"time": 1_700_000_000 + i, "open": start - i * step,
             "high": start - i * step + _RANGE, "low": start - i * step - _RANGE,
             "close": start - (i + 1) * step, "volume": 10} for i in range(n)]


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "predictions.json")
        tracker._PATH = pathlib.Path(self.path)

    def tearDown(self):
        self.tmp.cleanup()
        tracker._PATH = None

    def test_record_and_round_trip(self):
        plan = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                "stop": 0.99, "target": 1.02, "risk_reward": 2.0,
                "reasons": ["structure"], "warnings": []}
        stored = tracker.record_plan(plan)
        self.assertEqual(stored["symbol"], "EURUSD")
        out = tracker.summary()
        self.assertEqual(out["open"], 1)
        self.assertEqual(out["resolved"], 0)
        self.assertIn("none have resolved", tracker.format_summary())

    def test_bull_target_hits(self):
        plan = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                "stop": 0.99, "target": 1.05, "risk_reward": 2.0, "reasons": [], "warnings": []}
        tracker.record_plan(plan)
        tracker.update_tracked({"EURUSD": _rising()})
        out = tracker.summary()
        self.assertEqual(out["resolved"], 1)
        self.assertEqual(out["targets_hit"], 1)
        self.assertEqual(out["hit_rate"], 1.0)
        self.assertEqual(out["net_risk_units"], 0.05)

    def test_bull_stop_hits(self):
        # The path falls well below a 1.00 entry, so a 0.90 stop is reached.
        plan = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                "stop": 0.90, "target": 1.05, "risk_reward": 1.0, "reasons": [], "warnings": []}
        tracker.record_plan(plan)
        tracker.update_tracked({"EURUSD": _falling()})
        out = tracker.summary()
        self.assertEqual(out["stops_hit"], 1)
        self.assertEqual(out["net_risk_units"], -0.10)
        self.assertIn("stops hit 1", tracker.format_summary())

    def test_bear_target_hits(self):
        plan = {"symbol": "EURUSD", "bias": "bearish", "entry": 1.0,
                "stop": 1.02, "target": 0.95, "risk_reward": 1.0, "reasons": [], "warnings": []}
        tracker.record_plan(plan)
        tracker.update_tracked({"EURUSD": _falling()})
        out = tracker.summary()
        self.assertEqual(out["targets_hit"], 1)

    def test_no_price_means_still_open_not_guessed(self):
        plan = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                "stop": 0.99, "target": 1.02, "risk_reward": 2.0, "reasons": [], "warnings": []}
        tracker.record_plan(plan)
        tracker.update_tracked({})
        self.assertEqual(tracker.summary()["open"], 1)
        self.assertEqual(tracker.summary()["resolved"], 0)

    def test_a_flat_path_is_not_scored_as_a_hit(self):
        plan = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                "stop": 0.99, "target": 1.5, "risk_reward": 2.0, "reasons": [], "warnings": []}
        tracker.record_plan(plan)
        # A genuinely flat path: its low never reaches the 0.99 stop.
        flat = [{"time": i, "open": 1.0, "high": 1.005, "low": 0.995, "close": 1.0}
                for i in range(30)]
        tracker.update_tracked({"EURUSD": flat})
        self.assertEqual(tracker.summary()["open"], 1)

    def test_summary_never_claims_a_rate_from_nothing(self):
        tracker.clear()
        out = tracker.summary()
        self.assertIsNone(out["hit_rate"])
        self.assertIn("No hit rate", tracker.format_summary())

    def test_clear_removes_everything(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.99, "target": 1.02, "reasons": [], "warnings": []})
        self.assertEqual(tracker.clear(), 1)
        self.assertEqual(tracker.summary()["total"], 0)

    def test_file_is_json_and_contains_no_credentials(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.99, "target": 1.02, "reasons": [], "warnings": []})
        path = tracker._store_path()
        with path.open() as handle:
            raw = handle.read()
        json.loads(raw)
        self.assertNotIn("token", raw)
        self.assertNotIn("secret", raw)


if __name__ == "__main__":
    unittest.main()


class DuplicatePreventionTests(unittest.TestCase):
    """A refresh must not append the same call again."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        self.tmp.cleanup()
        tracker._PATH = None

    def _plan(self, target=1.10):
        return {"symbol": "EURUSD", "bias": "bullish", "conviction": "moderate",
                "score": 5, "entry": 1.05, "stop": 1.03, "target": target,
                "risk_reward": 2.0, "reasons": [], "warnings": []}

    def test_an_identical_open_plan_is_recognised(self):
        tracker.record_plan(self._plan())
        self.assertTrue(tracker.has_open(self._plan()))

    def test_a_different_target_is_a_different_call(self):
        tracker.record_plan(self._plan(target=1.10))
        self.assertFalse(tracker.has_open(self._plan(target=1.20)))

    def test_the_other_direction_is_a_different_call(self):
        tracker.record_plan(self._plan())
        other = self._plan()
        other["bias"] = "bearish"
        self.assertFalse(tracker.has_open(other))

    def test_a_resolved_plan_does_not_block_a_new_one(self):
        tracker.record_plan(self._plan())
        data = tracker._read_all()
        data["plans"][0]["status"] = "resolved"
        tracker._write_all(data)
        self.assertFalse(tracker.has_open(self._plan()))

    def test_record_new_appends_once(self):
        first = tracker.record_new(self._plan())
        second = tracker.record_new(self._plan())
        self.assertIsNotNone(first)
        self.assertIsNone(second, "the duplicate was recorded anyway")
        self.assertEqual(len(tracker.summary()["plans"]), 1)

    def test_a_plan_without_geometry_is_never_a_duplicate(self):
        tracker.record_plan(self._plan())
        broken = self._plan()
        broken["target"] = None
        self.assertFalse(tracker.has_open(broken))


class OutcomeOrderingTests(unittest.TestCase):
    """A plan that stops out and later rallies is a LOSS, not a win."""

    def _bars(self, closes):
        start = 1_700_000_000
        return [{"time": start + i * 3600, "open": c, "high": c, "low": c,
                 "close": c, "volume": 1} for i, c in enumerate(closes)]

    def test_a_stop_hit_before_a_later_target_is_graded_as_a_stop(self):
        record = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.00,
                  "stop": 0.99, "target": 1.05}
        candles = self._bars([1.00, 0.985, 0.99, 1.01, 1.06])
        verdict = tracker._resolve(record, candles)
        self.assertEqual(verdict["result"], "stop hit", verdict)

    def test_a_target_hit_before_a_later_stop_is_graded_as_a_target(self):
        record = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.00,
                  "stop": 0.99, "target": 1.05}
        candles = self._bars([1.00, 1.06, 1.07, 0.98])
        verdict = tracker._resolve(record, candles)
        self.assertEqual(verdict["result"], "target hit", verdict)

    def test_a_bar_that_trades_through_both_levels_is_a_stop(self):
        """A gap through the stop and a close back at the target is a loss."""
        record = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.00,
                  "stop": 0.99, "target": 1.05}
        bars = [{"time": 1_700_000_000, "open": 1.00, "high": 1.10,
                 "low": 0.98, "close": 1.05, "volume": 1}]
        verdict = tracker._resolve(record, bars)
        self.assertEqual(verdict["result"], "stop hit", verdict)

    def test_a_candle_without_high_low_still_grades_on_its_close(self):
        record = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.00,
                  "stop": 0.99, "target": 1.05}
        bars = [{"time": 1_700_000_000, "close": 1.06}]
        verdict = tracker._resolve(record, bars)
        self.assertEqual(verdict["result"], "target hit", verdict)

    def test_a_bearish_plan_stops_out_when_price_rallies_through_the_stop(self):
        record = {"symbol": "EURUSD", "bias": "bearish", "entry": 1.00,
                  "stop": 1.01, "target": 0.95}
        verdict = tracker._resolve(record, self._bars([1.00, 1.02, 0.94]))
        self.assertEqual(verdict["result"], "stop hit", verdict)


class NoTradeIsNotAPredictionTests(unittest.TestCase):
    """A flat answer must not enter the tracker as an open plan."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        self.tmp.cleanup()
        tracker._PATH = None

    def test_a_plan_without_levels_is_not_recorded(self):
        plan = {"symbol": "EURUSD", "bias": "neutral", "entry": None,
                "stop": None, "target": None, "reasons": [], "warnings": []}
        self.assertIsNone(tracker.record_plan(plan))
        self.assertEqual(tracker.summary()["total"], 0)

    def test_an_existing_open_plan_is_never_a_duplicate_of_a_flat_one(self):
        tracker.record_plan({"symbol": "EURUSD", "bias": "bullish", "entry": 1.0,
                             "stop": 0.99, "target": 1.05, "reasons": [], "warnings": []})
        flat = {"symbol": "EURUSD", "bias": "neutral", "entry": None,
                "stop": None, "target": None, "reasons": [], "warnings": []}
        self.assertFalse(tracker.has_open(flat))

    def test_nan_levels_are_not_geometry(self):
        self.assertFalse(tracker.has_geometry({"entry": float("nan"), "stop": 1.0, "target": 2.0}))
        self.assertFalse(tracker.has_geometry({"entry": True, "stop": 1.0, "target": 2.0}))

    def test_a_stored_record_without_levels_is_marked_invalid_not_left_open(self):
        with tracker._LOCK:
            data = tracker._read_all()
            data["plans"].append({"id": "old-1", "symbol": "EURUSD", "recorded_at": "x",
                                  "status": "open", "bias": "bullish",
                                  "entry": None, "stop": None, "target": None})
            tracker._write_all(data)
        tracker.update_tracked({"EURUSD": _rising()})
        out = tracker.summary()
        self.assertEqual(out["open"], 0)
        self.assertEqual(out["plans"][-1]["status"], "invalid")


class GradingWindowTests(unittest.TestCase):
    """A plan is graded on the path that FOLLOWED it, not on its own history.

    `market_plan_status` refreshes with the last 300 bars, so a plan formed on
    the final bar of that window was previously graded against all 300 bars —
    its own past. A bullish call on a rising chart came back "stopped out" from
    the dip at the start of the window, which made the tracker's one honest
    number wrong.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tracker._PATH = pathlib.Path(self.tmp.name) / "predictions.json"

    def tearDown(self):
        tracker._PATH = None
        self.tmp.cleanup()

    def _record(self, planned_at):
        plan = {"symbol": "EURUSD", "bias": "bullish", "entry": 1.02,
                "stop": 0.99, "target": 1.05, "reasons": [], "warnings": []}
        if planned_at is not None:
            plan["planned_at"] = planned_at
        return tracker.record_plan(plan)

    def test_bars_before_the_plan_do_not_grade_it(self):
        # Bar 0 trades down to 0.98 — through the 0.99 stop — then the plan is
        # recorded at bar 1 and price rises to the target. Old behaviour: stop.
        rows = _rising(start=1.02, step=0.01, n=40)
        rows[0] = dict(rows[0], low=0.98)
        record = self._record(planned_at=rows[1]["time"])
        tracker.update_tracked({"EURUSD": rows})
        out = tracker.summary()
        self.assertEqual(out["plans"][-1]["status"], "resolved")
        self.assertEqual(out["plans"][-1]["result"], "target hit")

    def test_the_bar_the_plan_was_formed_on_is_not_the_future(self):
        """Grading must start strictly AFTER the plan's last candle."""
        rows = _rising(start=1.02, step=0.01, n=40)
        rows[1] = dict(rows[1], low=0.98)          # would stop, but it is the past
        self._record(planned_at=rows[1]["time"])
        tracker.update_tracked({"EURUSD": rows})
        self.assertEqual(tracker.summary()["plans"][-1]["result"], "target hit")

    def test_a_plan_formed_on_the_last_bar_is_still_open(self):
        """No future bars exist, so there is nothing to grade — not a loss."""
        rows = _rising(start=1.02, step=0.01, n=40)
        self._record(planned_at=rows[-1]["time"])
        tracker.update_tracked({"EURUSD": rows})
        out = tracker.summary()
        self.assertEqual(out["plans"][-1]["status"], "open")
        self.assertEqual(out["resolved"], 0)

    def test_a_record_without_an_epoch_keeps_the_old_behaviour(self):
        """Honest fallback: no time recorded, so no cut can be made."""
        rows = _rising(start=1.02, step=0.01, n=40)
        self._record(planned_at=None)
        tracker.update_tracked({"EURUSD": rows})
        self.assertEqual(tracker.summary()["plans"][-1]["result"], "target hit")

    def test_a_bearish_plan_is_held_to_the_same_window(self):
        rows = _falling(start=1.02, step=0.01, n=40)
        rows[0] = dict(rows[0], high=1.06)         # through the target, but in the past
        plan = {"symbol": "EURUSD", "bias": "bearish", "entry": 1.02,
                "stop": 1.05, "target": 0.99, "reasons": [], "warnings": [],
                "planned_at": rows[1]["time"]}
        tracker.record_plan(plan)
        tracker.update_tracked({"EURUSD": rows})
        self.assertEqual(tracker.summary()["plans"][-1]["result"], "target hit")

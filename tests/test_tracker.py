import json
import os
import pathlib
import tempfile
import unittest

from trading import tracker


def _rising(start=1.00, step=0.01, n=40):
    return [{"time": 1_700_000_000 + i, "open": start + i * step,
             "high": start + i * step + 0.02, "low": start + i * step - 0.02,
             "close": start + (i + 1) * step, "volume": 10} for i in range(n)]


def _falling(start=1.00, step=0.01, n=40):
    """Closes begin at `start` and fall 0.01 per bar."""
    return [{"time": 1_700_000_000 + i, "open": start - i * step,
             "high": start - i * step + 0.02, "low": start - i * step - 0.02,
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
        flat = [{"time": i, "open": 1.0, "high": 1.01, "low": 0.99, "close": 1.0} for i in range(30)]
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

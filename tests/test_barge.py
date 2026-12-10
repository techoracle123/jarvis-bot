import unittest

from core.barge import (
    ENERGY_BLOCKS,
    ENERGY_MIN,
    ENERGY_RATIO,
    BargeDecision,
    BargeInGate,
    energy_breakout,
)


class EnergyBreakoutTests(unittest.TestCase):
    def test_quiet_room_never_fires(self):
        self.assertFalse(energy_breakout(0.05, 0.20, ENERGY_BLOCKS))

    def test_loud_but_short_does_not_fire(self):
        self.assertFalse(energy_breakout(0.9, 0.05, ENERGY_BLOCKS - 1))

    def test_sustained_loud_voice_fires(self):
        self.assertTrue(energy_breakout(0.9, 0.05, ENERGY_BLOCKS))

    def test_our_own_loud_voice_does_not_fire(self):
        # Playing loudly and hearing it back is echo, not an interruption.
        self.assertFalse(energy_breakout(0.5, 0.5, ENERGY_BLOCKS))

    def test_margin_is_wide_by_design(self):
        # Just above the minimum but below the echo ratio is not enough.
        level = max(ENERGY_MIN, 0.2 * ENERGY_RATIO) - 0.05
        self.assertFalse(energy_breakout(level, 0.2, ENERGY_BLOCKS))


class BargeInGateTests(unittest.TestCase):
    def test_content_path_requires_consecutive_blocks(self):
        gate = BargeInGate()
        self.assertIsNone(gate.feed(True, b"a", 3))
        self.assertIsNone(gate.feed(True, b"b", 3))
        self.assertIsNone(gate.feed(False, b"echo", 3))
        self.assertIsNone(gate.feed(True, b"c", 3))
        self.assertIsNone(gate.feed(True, b"d", 3))
        self.assertEqual(gate.feed(True, b"e", 3), [b"c", b"d", b"e"])

    def test_content_path_reports_the_reason(self):
        gate = BargeInGate()
        for block in (b"a", b"b"):
            gate.feed(True, block, 2)
        self.assertEqual(gate.last_decision.reason, "voice")
        self.assertTrue(gate.last_decision.fire)

    def test_energy_fallback_fires_when_echo_check_says_no(self):
        # The case the content check cannot handle: uncalibrated room, no echo
        # history, headphones. A sustained loud voice must still cut playback.
        gate = BargeInGate()
        self.assertIsNone(gate.feed(False, b"a", 3, level=0.9, echo_level=0.05))
        self.assertIsNone(gate.feed(False, b"b", 3, level=0.9, echo_level=0.05))
        fired = gate.feed(False, b"c", 3, level=0.9, echo_level=0.05)
        self.assertEqual(fired, [b"a", b"b", b"c"])
        self.assertEqual(gate.last_decision.reason, "energy")

    def test_a_single_loud_block_is_not_enough(self):
        gate = BargeInGate()
        self.assertIsNone(gate.feed(False, b"a", 3, level=0.9, echo_level=0.05))
        self.assertIsNone(gate.feed(False, b"b", 3, level=0.1, echo_level=0.05))
        self.assertIsNone(gate.feed(False, b"c", 3, level=0.9, echo_level=0.05))

    def test_reset_clears_both_counters(self):
        gate = BargeInGate()
        gate.feed(True, b"a", 2)
        gate.feed(False, b"b", 2, level=0.9, echo_level=0.05)
        gate.reset()
        self.assertIsNone(gate.feed(True, b"c", 2))
        self.assertFalse(gate.last_decision.fire)

    def test_decision_serialises_for_the_diagnostics_panel(self):
        decision = BargeDecision(True, "voice", blocks=3, required=3,
                                 level=0.42, echo_level=0.1)
        data = decision.as_dict()
        self.assertEqual(data["reason"], "voice")
        self.assertEqual(data["level"], 0.42)
        self.assertIsInstance(data["calibrated"], bool)


if __name__ == "__main__":
    unittest.main()

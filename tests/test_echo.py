import time
import unittest
from unittest.mock import patch

try:
    import numpy as np
except ImportError:
    np = None

from core.echo import EchoGuard


@unittest.skipIf(np is None, "numpy is required to test echo classification")
class EchoGuardTests(unittest.TestCase):
    def test_interruption_sensitivity_modes_are_configurable(self):
        fast = EchoGuard("fast")
        balanced = EchoGuard("balanced")
        resistant = EchoGuard("echo-resistant")
        self.assertEqual(fast.required_blocks, 2)
        self.assertGreater(balanced.required_blocks, fast.required_blocks)
        self.assertGreater(resistant.required_blocks, balanced.required_blocks)
        self.assertLess(fast.threshold, balanced.threshold)
        self.assertGreater(resistant.threshold, balanced.threshold)

    def test_unknown_interruption_sensitivity_falls_back_to_balanced(self):
        guard = EchoGuard("not-a-mode")
        self.assertEqual(guard.sensitivity, "balanced")
        guard.set_sensitivity("FAST")
        self.assertEqual(guard.sensitivity, "fast")

    def test_clearly_distinct_voice_can_interrupt_during_calibration(self):
        guard = EchoGuard()
        now = time.monotonic()
        reference = np.array([1.0, 0, 0, 0, 0, 0, 0, 0], dtype=np.float32)
        voice_over_echo = np.ones(8, dtype=np.float32)
        guard._hist.append((now, reference, 0.3))

        with patch("core.echo.band_energies", return_value=voice_over_echo):
            heard_voice = guard.is_user_speech(np.zeros(1024), 16000, 0.2, now + 0.001)

        self.assertTrue(heard_voice)
        # Do not teach the warm-up echo model that the user's voice is echo.
        self.assertEqual(guard._residuals, [])

    def test_noisy_room_interrupt_confirmation_is_capped_for_responsiveness(self):
        guard = EchoGuard()
        guard._floor = 0.30
        self.assertFalse(guard.reliable)
        self.assertEqual(guard.required_blocks, 4)

    def test_learned_echo_gain_allows_louder_similar_voice_to_interrupt(self):
        guard = EchoGuard()
        now = time.monotonic()
        guard._seen = 8
        guard._gain = 0.2
        guard._residuals = [0.10] * 16
        guard._floor = 0.10
        guard._head = 0.10
        reference = np.array([1.0, 0, 0, 0, 0, 0, 0, 0], dtype=np.float32)
        voice_over_echo = np.array([1.0, 0.15, 0, 0, 0, 0, 0, 0], dtype=np.float32)
        guard._hist.append((now, reference, 0.2))

        with patch("core.echo.band_energies", return_value=voice_over_echo):
            heard_voice = guard.is_user_speech(np.zeros(1024), 16000, 0.2, now + 0.001)

        self.assertTrue(heard_voice)

    def test_matching_speaker_echo_is_not_an_early_interrupt(self):
        guard = EchoGuard()
        now = time.monotonic()
        echo = np.array([1.0, 0, 0, 0, 0, 0, 0, 0], dtype=np.float32)
        guard._hist.append((now, echo, 0.3))

        with patch("core.echo.band_energies", return_value=echo):
            heard_voice = guard.is_user_speech(np.zeros(1024), 16000, 0.2, now + 0.001)

        self.assertFalse(heard_voice)
        self.assertEqual(len(guard._residuals), 1)


if __name__ == "__main__":
    unittest.main()

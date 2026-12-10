import array
import math
import unittest

from jarvis_bot.core.vad import (
    SpeechGate,
    SpeechGateConfig,
    estimate_noise_floor,
    frame_energy,
    frame_rms,
)


def tone(seconds=0.1, freq=220.0, level=0.5, rate=16000):
    n = int(rate * seconds)
    samples = array.array("h")
    for i in range(n):
        samples.append(int(level * 0.5 * 32767 * math.sin(2 * math.pi * freq * i / rate)))
    return samples.tobytes()


def silence(seconds=0.1, rate=16000):
    return b"\x00\x00" * int(rate * seconds)


def noise(seconds=0.1, level=0.01, rate=16000):
    import random

    rng = random.Random(7)
    samples = array.array("h")
    for _ in range(int(rate * seconds)):
        samples.append(int((rng.random() * 2 - 1) * level * 32767))
    return samples.tobytes()


class VadTests(unittest.TestCase):
    def test_energy_silence_vs_tone(self):
        self.assertEqual(frame_energy(silence(0.05)), 0.0)
        self.assertGreater(frame_energy(tone(0.05)), 1_000_000.0)

    def test_rms(self):
        self.assertAlmostEqual(frame_rms(silence(0.05)), 0.0)

    def test_noise_floor_robust(self):
        frames = [silence(0.05) for _ in range(8)] + [tone(0.05) for _ in range(2)]
        floor = estimate_noise_floor(frames)
        self.assertLess(floor, 1_000_000.0)

    def test_gate_detects_speech_and_reports_onset(self):
        gate = SpeechGate(SpeechGateConfig(min_speech_frames=2, min_speech_ms=60))
        ts = 1000.0
        results = []
        for i in range(8):
            results.append(gate.feed(tone(0.03), timestamp=ts + i * 0.03, frame_ms=30))
        self.assertTrue(any(r.is_speech for r in results))
        self.assertIsNotNone(gate.speech_started_at)
        self.assertGreaterEqual(gate.speech_started_at, ts)

    def test_gate_ignores_silence(self):
        gate = SpeechGate()
        for i in range(20):
            r = gate.feed(silence(0.03), timestamp=1000 + i * 0.03, frame_ms=30)
            self.assertFalse(r.is_speech)
        self.assertIsNone(gate.speech_started_at)

    def test_hysteresis_requires_sustained_speech(self):
        gate = SpeechGate(SpeechGateConfig(min_speech_frames=3, min_speech_ms=90))
        # A single loud frame must not latch speech.
        gate.feed(tone(0.03), timestamp=1000.0, frame_ms=30)
        self.assertFalse(gate.in_speech)

    def test_gate_returns_to_silence(self):
        gate = SpeechGate(
            SpeechGateConfig(
                min_speech_frames=2,
                min_speech_ms=30,
                min_silence_frames=3,
                hold_speech_ms=0,
            )
        )
        t = 1000.0
        for _ in range(6):
            gate.feed(tone(0.03), timestamp=t, frame_ms=30)
            t += 0.03
        self.assertTrue(gate.in_speech)
        for _ in range(10):
            gate.feed(silence(0.03), timestamp=t, frame_ms=30)
            t += 0.03
        self.assertFalse(gate.in_speech)

    def test_reset(self):
        gate = SpeechGate()
        for i in range(6):
            gate.feed(tone(0.03), timestamp=1000 + i * 0.03, frame_ms=30)
        gate.reset()
        self.assertFalse(gate.in_speech)
        self.assertIsNone(gate.speech_started_at)


if __name__ == "__main__":
    unittest.main()

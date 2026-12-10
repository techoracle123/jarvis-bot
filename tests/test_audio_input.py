import unittest

from jarvis_bot.core.audio_input import (
    InterruptionController,
    OutputEchoMonitor,
    SyntheticMicSource,
    diagnose_audio_path,
)
from jarvis_bot.core.audio_output import InterruptionPolicy, OutputQueue
from jarvis_bot.core.vad import SpeechGate, SpeechGateConfig


class SyntheticMicTests(unittest.TestCase):
    def test_script_advances(self):
        src = SyntheticMicSource([(0.1, "silence", 0.0), (0.1, "tone", 0.5)])
        src.start()
        self.assertIsNotNone(src.read_frame(30))
        self.assertTrue(src.is_open())
        src.stop()
        self.assertFalse(src.is_open())

    def test_exhaustion(self):
        src = SyntheticMicSource([(0.03, "tone", 0.5)])
        src.start()
        self.assertIsNotNone(src.read_frame(30))
        self.assertIsNone(src.read_frame(30))


class InterruptionControllerTests(unittest.TestCase):
    def test_onset_interrupts_queue_and_fires_callback(self):
        gate = SpeechGate(SpeechGateConfig(min_speech_frames=2, min_speech_ms=60))
        q = OutputQueue()
        q.enqueue(b"reply", "tts")
        onsets = []
        ctl = InterruptionController(
            gate=gate,
            queue=q,
            policy=InterruptionPolicy.from_sensitivity("fast"),
            on_interrupt=onsets.append,
        )
        # 0.15 s of silence, then 0.3 s of tone.
        src = SyntheticMicSource([(0.15, "silence", 0.0), (0.3, "tone", 0.5)])
        src.start()
        while True:
            frame = src.read_frame(30)
            if frame is None:
                break
            ctl.process_frame(frame.pcm, timestamp=frame.timestamp)
        self.assertEqual(len(onsets), 1)
        self.assertEqual(len(q), 0, "queued TTS must be dropped on interruption")
        self.assertEqual(ctl.stats.interruptions, 1)
        self.assertIsNotNone(ctl.stats.last_onset)

    def test_no_interruption_on_silence(self):
        ctl = InterruptionController()
        src = SyntheticMicSource([(0.3, "silence", 0.0)])
        src.start()
        while True:
            frame = src.read_frame(30)
            if frame is None:
                break
            ctl.process_frame(frame.pcm, timestamp=frame.timestamp)
        self.assertEqual(ctl.stats.interruptions, 0)

    def test_echo_suppression_prevents_interrupt(self):
        echo = OutputEchoMonitor(window_ms=500.0)
        ctl = InterruptionController(echo=echo)
        # Simulate assistant output playing across the whole capture window.
        echo.note_output(1000.0, 10.0)
        src = SyntheticMicSource([(0.3, "tone", 0.5)])
        src.start()
        base = 1000.0
        for i in range(10):
            frame = src.read_frame(30)
            if frame is None:
                break
            ctl.process_frame(frame.pcm, timestamp=base + i * 0.03)
        self.assertEqual(ctl.stats.interruptions, 0)
        self.assertGreater(ctl.stats.echo_suppressed, 0)

    def test_reset(self):
        ctl = InterruptionController()
        ctl.process_frame(b"\x00" * 640, timestamp=1.0)
        ctl.reset()
        self.assertEqual(ctl.stats.frames, 0)


class EchoMonitorTests(unittest.TestCase):
    def test_window(self):
        m = OutputEchoMonitor(window_ms=100.0)
        m.note_output(10.0, 0.2)
        self.assertTrue(m.is_probable_echo(10.05))
        self.assertTrue(m.is_probable_echo(9.95))
        self.assertFalse(m.is_probable_echo(11.0))


class DiagnosticsTests(unittest.TestCase):
    def test_report_shape(self):
        report = diagnose_audio_path(type("S", (), {"mic_device": None, "sample_rate": 16000, "frame_ms": 30})())
        d = report.as_dict()
        for key in ("backend", "devices", "echo_guard", "notes"):
            self.assertIn(key, d)


if __name__ == "__main__":
    unittest.main()

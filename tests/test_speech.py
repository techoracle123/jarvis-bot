import unittest

from jarvis_bot.core.speech import (
    ChunkedSynthesizer,
    NullSink,
    NullSTT,
    ProviderTransmission,
    RepeatedSynthesizer,
    SpeechPlayer,
    StaticFrameSTT,
    TranscriptBuffer,
    VoskFrameSTT,
)


class ProviderTransmissionTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(ProviderTransmission.IDLE.label, "idle")
        self.assertIn("blocked", ProviderTransmission.BLOCKED.label)
        self.assertIn("sending", ProviderTransmission.SENDING.label)


class SpeechPlayerTests(unittest.TestCase):
    def test_speak_and_drain(self):
        sink = NullSink()
        player = SpeechPlayer(synthesizer=RepeatedSynthesizer(count=3), sink=sink)
        n = player.speak("hello")
        self.assertEqual(n, 3)
        written = player.drain()
        self.assertEqual(written, 3)
        self.assertEqual(len(sink.chunks), 3)

    def test_interrupt_drops_queue_and_stops_sink(self):
        sink = NullSink()
        player = SpeechPlayer(synthesizer=RepeatedSynthesizer(count=5), sink=sink)
        player.speak("a long reply")
        dropped = player.interrupt()
        self.assertEqual(dropped, 5)
        self.assertEqual(sink.stopped, 1)
        self.assertEqual(player.drain(), 0)

    def test_chunked_synthesizer_sentences(self):
        chunks = list(ChunkedSynthesizer().synthesize("One. Two! Three?"))
        self.assertEqual(len(chunks), 3)
        # Every chunk is valid 16-bit PCM length.
        for c in chunks:
            self.assertEqual(len(c) % 2, 0)

    def test_events(self):
        events = []
        player = SpeechPlayer(
            synthesizer=RepeatedSynthesizer(count=2),
            sink=NullSink(),
            on_event=events.append,
        )
        player.speak("hi")
        player.drain()
        kinds = [e.kind for e in events]
        self.assertEqual(kinds[0], "started")
        self.assertIn("done", kinds)

    def test_is_speaking(self):
        player = SpeechPlayer(synthesizer=RepeatedSynthesizer(count=2), sink=NullSink())
        player.speak("x")
        self.assertTrue(player.is_speaking())
        player.drain()
        self.assertFalse(player.is_speaking())


class FrameSTTTests(unittest.TestCase):
    def test_null_stt(self):
        self.assertEqual(NullSTT().accept(b"\x00\x00"), (None, None))

    def test_static_stt(self):
        stt = StaticFrameSTT(final="listen only", frames=6, partial="thinking")
        for _ in range(4):
            self.assertEqual(stt.accept(b"x"), (None, None))
        self.assertEqual(stt.accept(b"x"), ("thinking", None))
        self.assertEqual(stt.accept(b"x"), (None, "listen only"))
        # Counter resets after a final.
        self.assertEqual(stt.accept(b"x"), (None, None))

    def test_static_reset(self):
        stt = StaticFrameSTT(frames=5)
        stt.accept(b"x")
        stt.reset()
        self.assertEqual(stt.accept(b"x"), (None, None))

    def test_vosk_requires_package(self):
        stt = VoskFrameSTT(model_path=None, sample_rate=16000)
        with self.assertRaises(RuntimeError):
            stt.accept(b"\x00\x00")
        self.assertIsNotNone(stt.error)


class TranscriptBufferTests(unittest.TestCase):
    def test_partial_final(self):
        partials, finals = [], []
        buf = TranscriptBuffer(on_partial=partials.append, on_final=finals.append)
        buf.partial("hello")
        buf.final("hello world")
        self.assertEqual(partials, ["hello"])
        self.assertEqual(finals, ["hello world"])


if __name__ == "__main__":
    unittest.main()

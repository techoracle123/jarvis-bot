import unittest

from jarvis_bot.core.audio_output import (
    AudioChunk,
    InterruptionPolicy,
    OutputQueue,
    prioritize_new_speech,
)


class PrioritizeTests(unittest.TestCase):
    def test_stale_mic_dropped_on_user_speech(self):
        now = 10.0
        chunks = [
            AudioChunk(b"old", now - 0.5, "mic", 1),
            AudioChunk(b"reply", now - 0.1, "tts", 2),
            AudioChunk(b"live", now + 0.01, "mic", 3),
        ]
        res = prioritize_new_speech(chunks, speech_started_at=now, now=now)
        self.assertEqual(res.dropped_mic, 1)
        kinds = [c.kind for c in res.kept]
        self.assertEqual(kinds, ["tts", "mic"])
        self.assertEqual(res.kept[-1].data, b"live")

    def test_all_stale_mic_dropped(self):
        now = 5.0
        chunks = [AudioChunk(b"a", now - 1.0, "loopback"), AudioChunk(b"b", now - 0.8, "mic")]
        res = prioritize_new_speech(chunks, speech_started_at=now, now=now)
        self.assertEqual(res.dropped_mic, 2)
        self.assertEqual(res.kept, [])

    def test_tts_never_dropped(self):
        now = 5.0
        chunks = [AudioChunk(b"a", now - 100.0, "tts")]
        res = prioritize_new_speech(chunks, speech_started_at=now, now=now)
        self.assertEqual(len(res.kept), 1)

    def test_sensitivity_table(self):
        fast = InterruptionPolicy.from_sensitivity("fast")
        slow = InterruptionPolicy.from_sensitivity("slow")
        self.assertLess(fast.stop_latency_ms, slow.stop_latency_ms)
        self.assertLess(fast.stale_age_ms, slow.stale_age_ms)
        self.assertEqual(InterruptionPolicy.from_sensitivity("nonsense").name, "fast")


class OutputQueueTests(unittest.TestCase):
    def test_interrupt_drops_only_tts(self):
        q = OutputQueue()
        q.enqueue(b"a", "tts")
        q.enqueue(b"b", "mic")
        q.enqueue(b"c", "assistant")
        dropped = q.interrupt(now=0.0)
        self.assertEqual(dropped, 2)
        self.assertEqual(q.kinds(), {"mic": 1})

    def test_prioritize_in_place(self):
        now = 2.0
        q = OutputQueue()
        q.enqueue(b"old", "mic", timestamp=now - 1.0)
        q.enqueue(b"live", "mic", timestamp=now + 0.01)
        q.enqueue(b"voice", "tts", timestamp=now - 0.5)
        res = q.prioritize(speech_started_at=now, now=now)
        self.assertEqual(res.dropped_mic, 1)
        self.assertEqual(len(q), 2)

    def test_clear_by_kind(self):
        q = OutputQueue()
        q.enqueue(b"a", "tts")
        q.enqueue(b"b", "mic")
        self.assertEqual(q.clear(("mic",)), 1)
        self.assertEqual(len(q), 1)

    def test_bounded(self):
        q = OutputQueue(max_chunks=4)
        for i in range(10):
            q.enqueue(b"x", "tts")
        self.assertLessEqual(len(q), 4)

    def test_drop_stale(self):
        q = OutputQueue()
        q.enqueue(b"old", "mic", timestamp=0.0)
        q.enqueue(b"new", "mic", timestamp=1.0)
        n = q.drop_stale(now=1.0)
        self.assertEqual(n, 1)
        self.assertEqual(len(q), 1)


if __name__ == "__main__":
    unittest.main()

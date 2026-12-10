"""Interrupting a spoken reply without touching a button.

The user's requirement: speech while Adesuwa is speaking must stop the playback
quickly and become the next user turn. The echo guard and the barge gate are
covered by `tests/test_barge.py`; this file drives the real `JarvisLive` path
that the microphone callback takes when it confirms a barge-in.
"""
from __future__ import annotations

import unittest

import _main_loader

main = _main_loader.load_main()
JarvisLive = main.JarvisLive


class _Queue:
    """Stands in for the asyncio queue the session reads from."""

    def __init__(self):
        self.items = []

    def put_nowait(self, item):
        self.items.append(item)

    def get_nowait(self):
        if not self.items:
            raise IndexError("empty")
        return self.items.pop(0)


def _session():
    session = object.__new__(JarvisLive)
    session.ui = type("UI", (), {
        "write_log": lambda self, text: None,
        "muted": False,
        "set_state": lambda self, state: None,
        "set_music_duck": lambda self, duck: None,
    })()
    session._asst_name = "Adesuwa"
    session.audio_in_queue = _Queue()      # output audio waiting to be played
    session.out_queue = _Queue()           # input audio waiting to be sent
    session._output_stream = None
    session._output_stream_lock = __import__("threading").RLock()
    session._is_speaking = True
    session._speaking_lock = __import__("threading").Lock()
    session._out_latency = 0.2
    session._barge_gate = main.BargeInGate()
    session._barge_lock = __import__("threading").Lock()
    session._barge_fired = False
    session._visemes = __import__("core.viseme", fromlist=["VisemeStream"]).VisemeStream()
    session._play_cursor = 12.0
    session._turn_done_event = None
    session._engine = None
    session._interrupted = False
    session._barge_in_pending = False
    return session


class BargeInTests(unittest.TestCase):
    def setUp(self):
        self.session = _session()

    def test_barge_in_stops_the_speaking_flag(self):
        self.assertTrue(self.session._is_speaking)
        self.session._on_voice_barge_in([b"pcm"])
        self.assertFalse(self.session._is_speaking, "the reply kept playing")

    def test_barge_in_drains_the_queued_reply_audio(self):
        for _ in range(5):
            self.session.audio_in_queue.put_nowait(b"queued")
        self.session._on_voice_barge_in([b"pcm"])
        self.assertEqual(self.session.audio_in_queue.items, [],
                         "queued speech was left in the playback queue")

    def test_barge_in_hands_the_user_frames_to_the_model(self):
        self.session._on_voice_barge_in([b"block-1", b"block-2"])
        sent = [item for item in self.session.out_queue.items if "data" in item]
        self.assertEqual([item["data"] for item in sent], [b"block-1", b"block-2"])

    def test_barge_in_marks_the_turn_as_interrupted(self):
        """The receive loop needs this to discard the cut-off transcript."""
        self.session._on_voice_barge_in([b"pcm"])
        self.assertTrue(self.session._interrupted)
        self.assertTrue(self.session._barge_in_pending)

    def test_the_mouth_is_reset(self):
        self.session._visemes.feed_text("hello there")
        self.session._on_voice_barge_in([b"pcm"])
        self.assertEqual(self.session._play_cursor, 0.0)

    def test_a_barge_without_a_queue_does_not_raise(self):
        self.session.out_queue = None
        self.session._on_voice_barge_in([b"pcm"])
        self.assertFalse(self.session._is_speaking)


if __name__ == "__main__":
    unittest.main()

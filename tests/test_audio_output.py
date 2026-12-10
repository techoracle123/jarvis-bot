import unittest

from core.audio_output import abort_and_restart


class FakeStream:
    def __init__(self):
        self.events = []
    def abort(self):
        self.events.append("abort")
    def start(self):
        self.events.append("start")


class InterruptibleOutputTests(unittest.TestCase):
    def test_abort_discards_device_queue_and_restarts_output(self):
        stream = FakeStream()
        self.assertTrue(abort_and_restart(stream))
        self.assertEqual(stream.events, ["abort", "start"])

    def test_missing_or_failed_stream_is_reported(self):
        self.assertFalse(abort_and_restart(None))

        class BrokenStream:
            def abort(self):
                raise RuntimeError("device unavailable")
        self.assertFalse(abort_and_restart(BrokenStream()))


if __name__ == "__main__":
    unittest.main()

"""QtCore-level test of the worker-thread -> signal contract.

QtWidgets/QtGui cannot load in this sandbox, but QtCore can, so this exercises
the real QThread + queued-signal path used by the GUI.
"""

import unittest

from PyQt6.QtCore import QCoreApplication, QMetaObject, Qt, QTimer

from jarvis_bot.core.audio_input import InterruptionController, SyntheticMicSource
from jarvis_bot.core.audio_output import InterruptionPolicy, OutputQueue
from jarvis_bot.core.vad import SpeechGate, SpeechGateConfig
from jarvis_bot.gui.signals import WorkerSignals
from jarvis_bot.gui.workers import AudioWorker, SpeechWorker, WorkerThread

APP = None


def setUpModule():
    global APP
    APP = QCoreApplication.instance() or QCoreApplication([])


class WorkerSignalTests(unittest.TestCase):
    def test_audio_worker_emits_interruption_from_worker_thread(self):
        signals = WorkerSignals()
        gate = SpeechGate(SpeechGateConfig(min_speech_frames=2, min_speech_ms=60))
        queue = OutputQueue()
        queue.enqueue(b"reply", "tts")
        controller = InterruptionController(gate=gate, queue=queue, policy=InterruptionPolicy.from_sensitivity("fast"))
        source = SyntheticMicSource([(0.15, "silence", 0.0), (0.4, "tone", 0.5)])
        worker = AudioWorker(controller, source, signals)
        thread = WorkerThread(worker)
        self.addCleanup(thread.shutdown)
        thread.start()

        received = []
        signals.interruption.connect(received.append)
        errors = []
        signals.error.connect(errors.append)

        QMetaObject.invokeMethod(worker, "start", Qt.ConnectionType.QueuedConnection)

        deadline = QTimer()
        deadline.setSingleShot(True)
        timed_out = []
        deadline.timeout.connect(lambda: timed_out.append(True))
        deadline.start(5000)
        while not received and not timed_out and not errors:
            APP.processEvents()
        deadline.stop()

        self.assertFalse(errors, errors)
        self.assertTrue(received, "interruption signal was not delivered")
        self.assertEqual(len(queue), 0, "queued TTS must be dropped on interruption")
        self.assertGreaterEqual(controller.stats.interruptions, 1)

        QMetaObject.invokeMethod(worker, "stop", Qt.ConnectionType.QueuedConnection)
        thread.shutdown()

    def test_speech_worker_delivers_events(self):
        from jarvis_bot.core.speech import NullSink, RepeatedSynthesizer, SpeechPlayer

        signals = WorkerSignals()
        player = SpeechPlayer(synthesizer=RepeatedSynthesizer(count=2), sink=NullSink())
        worker = SpeechWorker(player, signals)
        thread = WorkerThread(worker)
        self.addCleanup(thread.shutdown)
        thread.start()

        events = []
        signals.speech_event.connect(lambda *args: events.append(args))
        player.speak("hello")
        QMetaObject.invokeMethod(worker, "start", Qt.ConnectionType.QueuedConnection)

        deadline = QTimer()
        deadline.setSingleShot(True)
        timed_out = []
        deadline.timeout.connect(lambda: timed_out.append(True))
        deadline.start(3000)
        while not any(e[0] == "done" for e in events) and not timed_out:
            APP.processEvents()
        deadline.stop()
        self.assertTrue(any(e[0] == "done" for e in events), events)

        QMetaObject.invokeMethod(worker, "stop", Qt.ConnectionType.QueuedConnection)
        thread.shutdown()


    def test_audio_worker_emits_stt_transcripts(self):
        from jarvis_bot.core.speech import StaticFrameSTT

        signals = WorkerSignals()
        controller = InterruptionController()
        source = SyntheticMicSource([(0.2, "silence", 0.0)])
        stt = StaticFrameSTT(final="listen only", frames=6, partial="hmm")
        worker = AudioWorker(controller, source, signals, frame_ms=30, stt=stt)
        thread = WorkerThread(worker)
        self.addCleanup(thread.shutdown)
        thread.start()

        finals = []
        partials = []
        signals.transcript.connect(lambda kind, text: (finals if kind == "final" else partials).append(text))
        QMetaObject.invokeMethod(worker, "start", Qt.ConnectionType.QueuedConnection)

        deadline = QTimer()
        deadline.setSingleShot(True)
        timed_out = []
        deadline.timeout.connect(lambda: timed_out.append(True))
        deadline.start(3000)
        while not finals and not timed_out:
            APP.processEvents()
        deadline.stop()
        self.assertIn("listen only", finals)
        self.assertTrue(partials)

        QMetaObject.invokeMethod(worker, "stop", Qt.ConnectionType.QueuedConnection)
        thread.shutdown()


if __name__ == "__main__":
    unittest.main()

"""Worker objects that live on background QThreads.

None of these classes touch widgets. They emit :class:`WorkerSignals`; the GUI
connects them to slots that run on the Qt main thread.
"""

from __future__ import annotations


from PyQt6.QtCore import QObject, QTimer, QThread, pyqtSlot

from ..core.audio_input import InterruptionController, MicSource
from ..core.routines import FocusTimer, ReminderStore, RoutineRunner
from ..core.session import Session
from ..core.speech import SpeechPlayer
from ..core.trading import BacktestEngine, CostModel, SyntheticBarSource, Strategy
from .signals import WorkerSignals


class WorkerThread(QThread):
    """A QThread that owns a worker object.

    The worker is created on the main thread but moved here; ``run`` executes
    the thread event loop so queued slot calls are delivered.
    """

    def __init__(self, worker: QObject):
        super().__init__()
        self._worker = worker
        self._worker.moveToThread(self)

    def shutdown(self) -> None:
        self.requestInterruption()
        self.quit()
        if not self.wait(2000):
            self.terminate()
            self.wait(1000)


class AudioWorker(QObject):
    """Reads mic frames, runs VAD, and reports interruption."""

    def __init__(
        self,
        controller: InterruptionController,
        source: MicSource,
        signals: WorkerSignals,
        frame_ms: int = 30,
        stt=None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.controller = controller
        self.source = source
        self.signals = signals
        self.frame_ms = frame_ms
        self.stt = stt
        self._running = False
        self._timer = QTimer(self)
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._tick)
        # The controller already knows when speech starts; let it drive the
        # interruption signal instead of re-deriving the onset here.
        self.controller.on_interrupt = self._handle_interrupt

    def _handle_interrupt(self, onset: float) -> None:
        self.signals.interruption.emit(onset)

    @pyqtSlot()
    def start(self) -> None:
        try:
            self.source.start()
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"microphone: {exc}")
            return
        self._running = True
        self.signals.listening_changed.emit(True)
        self._timer.start()

    @pyqtSlot()
    def _tick(self) -> None:
        if not self._running:
            self._timer.stop()
            return
        frame = self.source.read_frame(self.frame_ms)
        if frame is None:
            self.stop()
            return
        result = self.controller.process_frame(frame.pcm, timestamp=frame.timestamp)
        self.signals.audio_level.emit(min(1.0, result.rms / 5000.0))
        self.signals.vad_state.emit(result.is_speech)
        if self.stt is not None:
            try:
                partial, final = self.stt.accept(frame.pcm)
            except Exception as exc:  # noqa: BLE001
                self.signals.error.emit(f"stt: {exc}")
                self.stt = None
            else:
                if partial:
                    self.signals.transcript.emit("partial", partial)
                if final:
                    self.signals.transcript.emit("final", final)

    @pyqtSlot()
    def stop(self) -> None:
        self._running = False
        self._timer.stop()
        try:
            self.source.stop()
        except Exception:  # noqa: BLE001
            pass
        self.signals.listening_changed.emit(False)


class SpeechWorker(QObject):
    """Drains the speech queue to the sink."""

    def __init__(self, player: SpeechPlayer, signals: WorkerSignals, parent: QObject | None = None):
        super().__init__(parent)
        self.player = player
        self.signals = signals
        self.player.set_event_callback(self._forward_event)
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)

    @pyqtSlot()
    def start(self) -> None:
        self._timer.start()

    @pyqtSlot()
    def stop(self) -> None:
        self._timer.stop()

    @pyqtSlot()
    def interrupt(self) -> None:
        self.player.interrupt()

    @pyqtSlot(str)
    def say(self, text: str) -> None:
        self.player.speak(text)

    def _forward_event(self, event) -> None:
        self.signals.speech_event.emit(event.kind, event.text, event.chunks)

    def _tick(self) -> None:
        try:
            self.player.drain()
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"speech: {exc}")


class CommandWorker(QObject):
    """Parses transcripts into commands off the GUI thread."""

    def __init__(self, session: Session, signals: WorkerSignals, parent: QObject | None = None):
        super().__init__(parent)
        self.session = session
        self.signals = signals

    @pyqtSlot(str, str)
    def on_transcript(self, kind: str, text: str) -> None:
        if kind == "final" and text:
            self.handle(text)

    @pyqtSlot(str)
    def handle(self, text: str) -> None:
        from ..core.voice_commands import parse_command

        command = parse_command(text)
        args = dict(command.args)
        args["raw"] = text
        self.signals.command_ready.emit(command.type.value, args)
        self.signals.state_changed.emit(
            {"last_command": command.type.value, "confidence": command.confidence, "raw": text}
        )


class RoutineWorker(QObject):
    def __init__(
        self,
        runner: RoutineRunner,
        reminders: ReminderStore,
        focus: FocusTimer,
        signals: WorkerSignals,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.runner = runner
        self.reminders = reminders
        self.focus = focus
        self.signals = signals
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)

    @pyqtSlot()
    def start(self) -> None:
        self._timer.start()

    @pyqtSlot()
    def stop(self) -> None:
        self._timer.stop()

    @pyqtSlot(str)
    def start_routine(self, name: str) -> None:
        try:
            self.runner.start(name)
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"routine: {exc}")

    @pyqtSlot()
    def stop_routine(self) -> None:
        self.runner.cancel("user")

    @pyqtSlot(str, float)
    def add_reminder(self, text: str, delay_s: float) -> None:
        reminder = self.reminders.add(text, delay_s)
        self.signals.routine_event.emit("reminder_set", f"reminder set: {reminder.text}")

    @pyqtSlot(float)
    def start_focus(self, minutes: float) -> None:
        self.focus.start(minutes)
        self.signals.focus_state.emit(True, self.focus.remaining())

    @pyqtSlot()
    def stop_focus(self) -> None:
        self.focus.stop()
        self.signals.focus_state.emit(False, 0.0)

    def _tick(self) -> None:
        for ev in self.runner.tick():
            self.signals.routine_event.emit(ev.kind, ev.message)
        for reminder in self.reminders.due():
            self.signals.reminder_due.emit(reminder.id, reminder.text)
        self.signals.focus_state.emit(self.focus.is_active(), self.focus.remaining())


class TradingWorker(QObject):
    """Runs read-only backtests off the GUI thread."""

    def __init__(self, signals: WorkerSignals, parent: QObject | None = None):
        super().__init__(parent)
        self.signals = signals

    @pyqtSlot(str, str, int, int)
    def run_backtest(self, symbol: str, strategy_name: str, fast: int, slow: int) -> None:
        try:
            bars = SyntheticBarSource(n=260, seed=hash(symbol) % 10_000).load()
            strategy: Strategy
            if strategy_name == "ma_cross":
                strategy = _safe_ma(strategy_name, fast, slow)
            else:
                from ..core.trading import MovingAverageCross

                strategy = MovingAverageCross(fast, slow)
            engine = BacktestEngine(costs=CostModel(), initial_equity=10_000.0)
            result = engine.run(bars, strategy, symbol=symbol)
            self.signals.trading_result.emit(result.summary())
        except Exception as exc:  # noqa: BLE001
            self.signals.trading_error.emit(str(exc))


def _safe_ma(_name: str, fast: int, slow: int):
    from ..core.trading import MovingAverageCross

    if fast <= 0 or slow <= 0 or fast >= slow:
        raise ValueError("require 0 < fast < slow")
    return MovingAverageCross(fast, slow)


class BuilderWorker(QObject):
    """Executes project-builder steps with progress and cancellation."""

    def __init__(self, signals: WorkerSignals, parent: QObject | None = None):
        super().__init__(parent)
        self.signals = signals
        self.builder = None

    def attach(self, builder) -> None:
        self.builder = builder
        builder._on_event = self._forward  # noqa: SLF001

    def _forward(self, event) -> None:
        self.signals.builder_event.emit(
            {
                "kind": event.kind,
                "step_id": event.step_id,
                "message": event.message,
                "progress": event.progress,
            }
        )

    @pyqtSlot(int)
    def run_step(self, index: int) -> None:
        if self.builder is None:
            return
        try:
            self.builder.execute_step(index)
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"builder: {exc}")

    @pyqtSlot()
    def cancel(self) -> None:
        if self.builder is not None:
            self.builder.cancel()

    @pyqtSlot()
    def verify(self) -> None:
        if self.builder is None:
            return
        try:
            result = self.builder.verify()
            self.signals.builder_event.emit(
                {
                    "kind": "verify",
                    "step_id": "",
                    "message": result.message,
                    "progress": 1.0,
                    "passed": result.passed,
                }
            )
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"verify: {exc}")

    @pyqtSlot()
    def rollback(self) -> None:
        if self.builder is None:
            return
        try:
            restored = self.builder.rollback()
            self.signals.builder_event.emit(
                {
                    "kind": "rollback",
                    "step_id": "",
                    "message": f"restored {restored} file(s)",
                    "progress": 1.0,
                }
            )
        except Exception as exc:  # noqa: BLE001
            self.signals.error.emit(f"rollback: {exc}")

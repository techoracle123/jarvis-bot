"""Application entry point.

Builds the runtime, starts worker threads, and runs the Qt event loop. Heavy
work (audio capture, speech playback, command parsing, routines, backtests,
project steps) happens on worker threads; widgets are touched only from the
main thread through signals.
"""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

from .config import Settings, load_settings, save_settings
from .core.audio_input import InterruptionController, PyAudioSource, SoundDeviceSource
from .core.audio_output import InterruptionPolicy, OutputQueue
from .core.listen_notes import ListenNotes
from .core.memory import MemoryStore
from .core.news import NewsService
from .core.project_builder import ProjectBuilder
from .core.routines import FocusTimer, ReminderStore, RoutineLibrary, RoutineRunner
from .core.session import Mode, Session
from .core.speech import (
    ChunkedSynthesizer,
    NullSink,
    NullSTT,
    SpeechPlayer,
    StaticFrameSTT,
    VoskFrameSTT,
)
from .core.tasks import TaskManager
from .core.teaching import TeachingEngine
from .core.trading import CostModel, PaperJournal
from .gui.signals import StyleSignals, WorkerSignals
from .gui.workers import (
    AudioWorker,
    BuilderWorker,
    CommandWorker,
    RoutineWorker,
    SpeechWorker,
    TradingWorker,
    WorkerThread,
)
from .runtime import Runtime

if TYPE_CHECKING:
    from .gui.window import MainWindow


def make_mic_source(settings: Settings):
    """Pick a capture backend, preferring sounddevice then PyAudio."""
    try:
        import sounddevice  # noqa: F401

        return SoundDeviceSource(settings.sample_rate, settings.frame_ms, settings.mic_device)
    except Exception:  # noqa: BLE001
        pass
    try:
        import pyaudio  # noqa: F401

        return PyAudioSource(settings.sample_rate, settings.frame_ms, settings.mic_device)
    except Exception:  # noqa: BLE001
        pass
    raise RuntimeError("no microphone backend available (install sounddevice or PyAudio)")


def make_stt(settings: Settings, demo: bool = False):
    """Pick an offline STT engine. Vosk is optional; NullSTT is the fallback."""
    if demo:
        return StaticFrameSTT()
    try:
        import vosk  # noqa: F401

        return VoskFrameSTT(settings.stt_model_path, settings.sample_rate)
    except Exception:  # noqa: BLE001
        return NullSTT()


def build_runtime(settings: Settings) -> Runtime:
    signals = WorkerSignals()
    style_signals = StyleSignals()
    session = Session()
    policy = InterruptionPolicy.from_sensitivity(settings.interruption_sensitivity)
    controller = InterruptionController(
        queue=OutputQueue(policy=policy),
        policy=policy,
    )
    player = SpeechPlayer(
        synthesizer=ChunkedSynthesizer(),
        sink=NullSink(),
        policy=policy,
    )
    return Runtime(
        settings=settings,
        session=session,
        memory=MemoryStore(),
        tasks=TaskManager(),
        notes=ListenNotes(),
        teaching=TeachingEngine(),
        routine_runner=RoutineRunner(RoutineLibrary.with_defaults()),
        reminders=ReminderStore(),
        focus=FocusTimer(),
        news=NewsService(settings=settings),
        player=player,
        controller=controller,
        journal=PaperJournal(costs=CostModel()),
        builder=ProjectBuilder(max_steps=settings.project_builder_max_steps),
        signals=signals,
        style_signals=style_signals,
    )


def build_workers(runtime: Runtime, mic_source, stt=None) -> dict[str, tuple[WorkerThread, object]]:
    signals = runtime.signals
    speech = SpeechWorker(runtime.player, signals)
    command = CommandWorker(runtime.session, signals)
    routine = RoutineWorker(runtime.routine_runner, runtime.reminders, runtime.focus, signals)
    trading = TradingWorker(signals)
    builder = BuilderWorker(signals)
    builder.attach(runtime.builder)

    workers = {
        "speech": (WorkerThread(speech), speech),
        "command": (WorkerThread(command), command),
        "routine": (WorkerThread(routine), routine),
        "trading": (WorkerThread(trading), trading),
        "builder": (WorkerThread(builder), builder),
    }
    if mic_source is not None:
        audio = AudioWorker(
            runtime.controller,
            mic_source,
            signals,
            frame_ms=runtime.settings.frame_ms,
            stt=stt,
        )
        workers["audio"] = (WorkerThread(audio), audio)
    return workers


def wire(window: MainWindow, workers: dict[str, tuple[WorkerThread, object]]) -> None:
    speech = workers["speech"][1]
    routine = workers["routine"][1]
    trading = workers["trading"][1]
    builder = workers["builder"][1]

    window.say_requested.connect(speech.say)
    window.speech_interrupt_requested.connect(speech.interrupt)
    window.routine_start_requested.connect(routine.start_routine)
    window.routine_stop_requested.connect(routine.stop_routine)
    window.reminder_requested.connect(routine.add_reminder)
    window.focus_start_requested.connect(routine.start_focus)
    window.focus_stop_requested.connect(routine.stop_focus)
    window.backtest_requested.connect(trading.run_backtest)
    window.builder_step_requested.connect(builder.run_step)
    window.builder_cancel_requested.connect(builder.cancel)
    window.builder_verify_requested.connect(builder.verify)
    window.builder_rollback_requested.connect(builder.rollback)


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="adesuwa", description="Adesuwa desktop assistant")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--diagnostics", action="store_true", help="print diagnostics and exit")
    parser.add_argument("--no-audio", action="store_true", help="do not start the microphone worker")
    parser.add_argument("--demo-stt", action="store_true", help="use a scripted STT utterance instead of a real recognizer")
    args = parser.parse_args(argv)

    if args.version:
        from . import __version__

        print(__version__)
        return 0

    settings = load_settings()
    if args.diagnostics:
        from .core.diagnostics import collect_diagnostics

        report = collect_diagnostics(settings)
        print(report.render_text())
        return 0

    from PyQt6.QtWidgets import QApplication

    from .gui.window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("Adesuwa")
    app.setApplicationVersion(__import__("jarvis_bot").__version__)

    runtime = build_runtime(settings)
    try:
        mic_source = None if args.no_audio else make_mic_source(settings)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: {exc}", file=sys.stderr)
        mic_source = None

    stt = make_stt(settings, demo=args.demo_stt)
    workers = build_workers(runtime, mic_source, stt)
    window = MainWindow(runtime)
    wire(window, workers)
    # Final transcripts are parsed on the command worker's thread.
    runtime.signals.transcript.connect(workers["command"][1].on_transcript)
    window.show()

    for name, (thread, worker) in workers.items():
        thread.start()
        if name == "speech":
            worker.start()
        elif name == "command":
            pass
        elif name == "routine":
            worker.start()
        elif name == "audio":
            # Start the capture loop after the UI is up.
            from PyQt6.QtCore import QMetaObject, Qt as _Qt

            QMetaObject.invokeMethod(worker, "start", _Qt.ConnectionType.QueuedConnection)

    try:
        exit_code = app.exec()
    finally:
        for _name, (thread, _worker) in workers.items():
            thread.shutdown()
        runtime.builder.cleanup()
        if runtime.settings.listen_only_on_start:
            runtime.session.transition(Mode.NORMAL, reason="shutdown")
        save_settings(runtime.settings)
    return exit_code


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()

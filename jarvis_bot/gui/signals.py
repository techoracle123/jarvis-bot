"""Qt signals shared by workers and the UI.

Signals are defined once here. Workers emit; the GUI connects slots. Because
workers live in their own threads, PyQt queues these emissions onto the GUI
thread, so widgets are only ever touched there.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class WorkerSignals(QObject):
    # core state / transcript
    state_changed = pyqtSignal(dict)
    transcript = pyqtSignal(str, str)  # kind ('partial'|'final'), text
    command_ready = pyqtSignal(str, dict)  # command type value, args
    mode_changed = pyqtSignal(str)  # mode value
    notes_changed = pyqtSignal()

    # audio / interruption
    interruption = pyqtSignal(float)  # onset timestamp
    audio_level = pyqtSignal(float)  # 0..1
    vad_state = pyqtSignal(bool)

    # speech playback
    speech_event = pyqtSignal(str, str, int)  # kind, text, chunks

    # routines / reminders / focus
    routine_event = pyqtSignal(str, str)  # kind, message
    reminder_due = pyqtSignal(str, str)  # id, text
    focus_state = pyqtSignal(bool, float)  # active, remaining seconds

    # trading
    trading_result = pyqtSignal(dict)
    trading_error = pyqtSignal(str)

    # project builder
    builder_event = pyqtSignal(dict)  # kind, step_id, message, progress

    # memories / tasks
    memories_changed = pyqtSignal()
    tasks_changed = pyqtSignal()

    # diagnostics
    diagnostics_ready = pyqtSignal(dict)

    # generic error
    error = pyqtSignal(str)

    # listening indicator
    listening_changed = pyqtSignal(bool)


class StyleSignals(QObject):
    """HUD style -> floating hologram."""

    style_changed = pyqtSignal(str, str, str, str)  # centrepiece, theme, expression, status
    visibility_changed = pyqtSignal(bool)

"""Shared runtime state passed to the GUI and workers."""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Settings
from .core.audio_input import InterruptionController
from .core.listen_notes import ListenNotes
from .core.memory import MemoryStore
from .core.news import NewsService
from .core.routines import FocusTimer, ReminderStore, RoutineRunner
from .core.session import Session
from .core.speech import SpeechPlayer
from .core.tasks import TaskManager
from .core.teaching import TeachingEngine
from .core.trading import PaperJournal
from .core.project_builder import ProjectBuilder
from .gui.signals import StyleSignals, WorkerSignals


@dataclass
class Runtime:
    settings: Settings
    session: Session
    memory: MemoryStore
    tasks: TaskManager
    notes: ListenNotes
    teaching: TeachingEngine
    routine_runner: RoutineRunner
    reminders: ReminderStore
    focus: FocusTimer
    news: NewsService
    player: SpeechPlayer
    controller: InterruptionController
    journal: PaperJournal
    builder: ProjectBuilder
    signals: WorkerSignals = field(default_factory=WorkerSignals)
    style_signals: StyleSignals = field(default_factory=StyleSignals)

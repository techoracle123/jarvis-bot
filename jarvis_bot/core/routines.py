"""Multi-step routines, reminders, and focus sessions.

Pure logic, driven by an injected clock so tests can advance time
deterministically. The worker layer calls :meth:`RoutineRunner.tick` and
forwards events to the UI thread; reminders fire once when due.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class RoutineStep:
    name: str
    instruction: str = ""
    duration_s: float = 0.0


@dataclass
class Routine:
    name: str
    steps: list[RoutineStep] = field(default_factory=list)

    def add_step(self, name: str, instruction: str = "", duration_s: float = 0.0) -> None:
        self.steps.append(RoutineStep(name, instruction, duration_s))


class RoutineLibrary:
    """Named routines the user can start by voice."""

    def __init__(self) -> None:
        self._routines: dict[str, Routine] = {}

    def register(self, routine: Routine) -> None:
        self._routines[routine.name.lower()] = routine

    def get(self, name: str) -> Routine | None:
        return self._routines.get(name.lower())

    def names(self) -> list[str]:
        return sorted({r.name for r in self._routines.values()})

    def remove(self, name: str) -> bool:
        return self._routines.pop(name.lower(), None) is not None

    @classmethod
    def with_defaults(cls) -> "RoutineLibrary":
        lib = cls()
        morning = Routine("morning")
        morning.add_step("review", "Review today's tasks and calendar", 120)
        morning.add_step("focus", "Start a 25 minute focus block", 1500)
        morning.add_step("news", "Read news only if enabled", 300)
        lib.register(morning)

        shutdown = Routine("shutdown")
        shutdown.add_step("summary", "Summarize what was completed", 60)
        shutdown.add_step("memories", "Offer to save anything worth keeping", 60)
        lib.register(shutdown)

        classroom = Routine("classroom")
        classroom.add_step("listen", "Listen-only transcription", 0)
        classroom.add_step("answer", "Answer the question audibly", 0)
        classroom.add_step("quiet", "Return to quiet listening", 0)
        lib.register(classroom)
        return lib


@dataclass
class RoutineEvent:
    kind: str  # started | step_started | step_completed | completed | cancelled
    routine: str
    step_index: int = -1
    step_name: str = ""
    message: str = ""


class RoutineRunner:
    """Runs one routine at a time; time-based steps advance on tick()."""

    def __init__(
        self,
        library: RoutineLibrary | None = None,
        clock=time.monotonic,
        on_event: Callable[[RoutineEvent], None] | None = None,
    ) -> None:
        self.library = library or RoutineLibrary.with_defaults()
        self._clock = clock
        self._on_event = on_event
        self._active: Routine | None = None
        self._index = 0
        self._step_started_at = 0.0
        self._finished: list[str] = []

    @property
    def active(self) -> Routine | None:
        return self._active

    @property
    def current_step(self) -> RoutineStep | None:
        if self._active is None or not (0 <= self._index < len(self._active.steps)):
            return None
        return self._active.steps[self._index]

    def start(self, name: str) -> RoutineEvent:
        routine = self.library.get(name)
        if routine is None:
            raise KeyError(f"unknown routine: {name}")
        self._active = routine
        self._index = 0
        self._step_started_at = self._clock()
        ev = RoutineEvent("started", routine.name, message=f"Started {routine.name}")
        self._emit(ev)
        if routine.steps:
            step = routine.steps[0]
            self._emit(
                RoutineEvent(
                    "step_started",
                    routine.name,
                    0,
                    step.name,
                    step.instruction or step.name,
                )
            )
        else:
            self._finish()
        return ev

    def tick(self) -> list[RoutineEvent]:
        """Advance time-based steps. Returns events emitted this tick."""
        events: list[RoutineEvent] = []
        if self._active is None:
            return events
        step = self.current_step
        if step is None:
            return events
        if step.duration_s <= 0:
            # Instruction-only step: it completes on the next tick so the user
            # has a chance to act; a zero-duration step is not auto-skipped
            # without a tick from the caller.
            pass
        elapsed = self._clock() - self._step_started_at
        if step.duration_s > 0 and elapsed < step.duration_s:
            return events
        events.append(
            RoutineEvent(
                "step_completed",
                self._active.name,
                self._index,
                step.name,
                f"Completed {step.name}",
            )
        )
        self._index += 1
        if self._index >= len(self._active.steps):
            events.append(self._finish())
        else:
            nxt = self._active.steps[self._index]
            self._step_started_at = self._clock()
            events.append(
                RoutineEvent(
                    "step_started",
                    self._active.name,
                    self._index,
                    nxt.name,
                    nxt.instruction or nxt.name,
                )
            )
        for ev in events:
            self._emit(ev)
        return events

    def cancel(self, reason: str = "user") -> RoutineEvent | None:
        if self._active is None:
            return None
        ev = RoutineEvent(
            "cancelled", self._active.name, self._index, message=f"Cancelled: {reason}"
        )
        self._active = None
        self._index = 0
        self._emit(ev)
        return ev

    def _finish(self) -> RoutineEvent:
        assert self._active is not None
        name = self._active.name
        self._finished.append(name)
        ev = RoutineEvent("completed", name, message=f"Finished {name}")
        self._active = None
        self._index = 0
        return ev

    def _emit(self, ev: RoutineEvent) -> None:
        if self._on_event is not None:
            self._on_event(ev)

    @property
    def finished(self) -> list[str]:
        return list(self._finished)


@dataclass
class Reminder:
    id: str
    text: str
    due_at: float
    created_at: float
    fired: bool = False


class ReminderStore:
    """Simple due-time reminders. No OS notification integration by default."""

    def __init__(self, clock=time.monotonic, max_items: int = 100) -> None:
        self._clock = clock
        self._items: list[Reminder] = []
        self._max = max(1, int(max_items))

    def add(self, text: str, delay_s: float) -> Reminder:
        now = self._clock()
        item = Reminder(
            id=uuid.uuid4().hex,
            text=" ".join(str(text).split()),
            due_at=now + max(0.0, float(delay_s)),
            created_at=now,
        )
        self._items.append(item)
        self._items = self._items[-self._max :]
        return item

    def due(self, now: float | None = None) -> list[Reminder]:
        now = self._clock() if now is None else now
        ready = [r for r in self._items if not r.fired and r.due_at <= now]
        for r in ready:
            r.fired = True
        return ready

    def pending(self) -> list[Reminder]:
        return [r for r in self._items if not r.fired]

    def cancel(self, reminder_id: str) -> bool:
        before = len(self._items)
        self._items = [r for r in self._items if r.id != reminder_id]
        return len(self._items) < before

    def clear_fired(self) -> int:
        before = len(self._items)
        self._items = [r for r in self._items if not r.fired]
        return before - len(self._items)


@dataclass
class FocusSession:
    started_at: float
    duration_s: float
    label: str = "focus"

    def remaining(self, now: float) -> float:
        return max(0.0, self.started_at + self.duration_s - now)

    def is_active(self, now: float) -> bool:
        return self.remaining(now) > 0


class FocusTimer:
    """A bounded focus block; tools can be silenced while it runs."""

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._session: FocusSession | None = None

    def start(self, minutes: float, label: str = "focus") -> FocusSession:
        self._session = FocusSession(self._clock(), max(0.0, float(minutes) * 60), label)
        return self._session

    def stop(self) -> FocusSession | None:
        s = self._session
        self._session = None
        return s

    @property
    def session(self) -> FocusSession | None:
        return self._session

    def is_active(self) -> bool:
        return self._session is not None and self._session.is_active(self._clock())

    def remaining(self) -> float:
        if self._session is None:
            return 0.0
        return self._session.remaining(self._clock())


def parse_duration_minutes(text: str, default: float = 25.0) -> float:
    """Extract a number of minutes from a phrase; default when absent."""
    import re

    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:min|minutes?)", text.lower())
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1))
    return default

"""Task controls and activity history.

A small, dependency-free task list with an append-only activity log. The GUI
shows the log and offers start/stop/cancel; the log is what makes "what did
you do?" answerable. Nothing here executes anything.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum


class TaskStatus(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


@dataclass
class Task:
    id: str
    title: str
    status: str = TaskStatus.PENDING.value
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    mode: str = "normal"
    result: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ActivityEvent:
    timestamp: float
    action: str
    detail: str = ""
    status: str = "info"

    def as_dict(self) -> dict:
        return asdict(self)


class TaskManager:
    def __init__(self, max_history: int = 200, clock=time.time) -> None:
        self._clock = clock
        self._tasks: dict[str, Task] = {}
        self._history: list[ActivityEvent] = []
        self._max_history = max(1, int(max_history))

    def log(self, action: str, detail: str = "", status: str = "info") -> ActivityEvent:
        ev = ActivityEvent(self._clock(), action, detail, status)
        self._history.append(ev)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]
        return ev

    def add_task(self, title: str, mode: str = "normal") -> Task:
        task = Task(id=uuid.uuid4().hex, title=title, mode=mode)
        self._tasks[task.id] = task
        self.log("task_created", title)
        return task

    def start(self, task_id: str) -> Task | None:
        task = self._tasks.get(task_id)
        if not task:
            return None
        task.status = TaskStatus.IN_PROGRESS.value
        task.updated_at = self._clock()
        self.log("task_started", task.title)
        return task

    def complete(self, task_id: str, result: str = "") -> Task | None:
        task = self._tasks.get(task_id)
        if not task:
            return None
        task.status = TaskStatus.DONE.value
        task.result = result
        task.updated_at = self._clock()
        self.log("task_completed", task.title)
        return task

    def cancel(self, task_id: str, reason: str = "") -> Task | None:
        task = self._tasks.get(task_id)
        if not task:
            return None
        task.status = TaskStatus.CANCELLED.value
        task.updated_at = self._clock()
        self.log("task_cancelled", task.title, reason)
        return task

    def tasks(self, status: str | None = None) -> list[Task]:
        items = list(self._tasks.values())
        if status:
            items = [t for t in items if t.status == status]
        return sorted(items, key=lambda t: t.updated_at, reverse=True)

    def history(self, limit: int = 50) -> list[ActivityEvent]:
        return list(self._history[-max(1, int(limit)) :])

    def history_snapshot(self) -> list[dict]:
        return [e.as_dict() for e in self.history()]

    def stats(self) -> dict:
        out = {s.value: 0 for s in TaskStatus}
        for t in self._tasks.values():
            out[t.status] = out.get(t.status, 0) + 1
        return out

    def clear_finished(self) -> int:
        drop = [
            tid
            for tid, t in self._tasks.items()
            if t.status in (TaskStatus.DONE.value, TaskStatus.CANCELLED.value)
        ]
        for tid in drop:
            del self._tasks[tid]
        self.log("tasks_cleared", f"{len(drop)} finished tasks removed")
        return len(drop)

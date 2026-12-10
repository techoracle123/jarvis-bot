"""Conversation session and mode state machine.

Qt-free so it can be unit-tested. The worker layer observes transitions and
forwards them to the GUI through signals; the GUI never mutates this directly
from a worker thread.

Modes
------
NORMAL            assistant may speak and use tools.
LISTEN_ONLY       assistant stays silent, blocks tools, keeps transcribing.
TEACHING          answers spoken classroom questions audibly, then returns to
                  quiet listening.
TRADING           read-only trading workspace.
PROJECT_BUILDER   bounded project workflow.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable


class Mode(Enum):
    NORMAL = "normal"
    LISTEN_ONLY = "listen_only"
    TEACHING = "teaching"
    TRADING = "trading"
    PROJECT_BUILDER = "project_builder"

    @property
    def is_silent(self) -> bool:
        return self is Mode.LISTEN_ONLY

    @property
    def blocks_tools(self) -> bool:
        return self in {Mode.LISTEN_ONLY}

    @property
    def shows_trading(self) -> bool:
        return self is Mode.TRADING

    @property
    def shows_project_builder(self) -> bool:
        return self is Mode.PROJECT_BUILDER


# Allowed transitions. Anything not listed is rejected, which keeps the mode
# machine auditable and prevents a stray "teaching mode" from opening the
# trading workspace.
_TRANSITIONS: dict[Mode, set[Mode]] = {
    Mode.NORMAL: {Mode.LISTEN_ONLY, Mode.TEACHING, Mode.TRADING, Mode.PROJECT_BUILDER},
    Mode.LISTEN_ONLY: {Mode.NORMAL, Mode.TEACHING, Mode.TRADING, Mode.PROJECT_BUILDER},
    Mode.TEACHING: {Mode.NORMAL, Mode.LISTEN_ONLY, Mode.TRADING, Mode.PROJECT_BUILDER},
    Mode.TRADING: {Mode.NORMAL, Mode.LISTEN_ONLY, Mode.TEACHING, Mode.PROJECT_BUILDER},
    Mode.PROJECT_BUILDER: {Mode.NORMAL, Mode.LISTEN_ONLY, Mode.TEACHING, Mode.TRADING},
}


@dataclass
class ModeTransition:
    previous: Mode
    current: Mode
    reason: str
    timestamp: float


@dataclass
class SessionState:
    mode: Mode = Mode.NORMAL
    provider_transmission: str = "idle"  # idle | sending | receiving | blocked
    interruption_sensitivity: str = "fast"
    classroom_question_count: int = 0
    last_user_utterance: str = ""
    last_assistant_utterance: str = ""
    transitions: list[ModeTransition] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)

    def snapshot(self) -> dict:
        return {
            "mode": self.mode.value,
            "provider_transmission": self.provider_transmission,
            "interruption_sensitivity": self.interruption_sensitivity,
            "classroom_question_count": self.classroom_question_count,
            "last_user_utterance": self.last_user_utterance,
            "last_assistant_utterance": self.last_assistant_utterance,
            "uptime_s": round(time.monotonic() - self.started_at, 3),
            "transitions": [
                {
                    "from": t.previous.value,
                    "to": t.current.value,
                    "reason": t.reason,
                    "timestamp": t.timestamp,
                }
                for t in self.transitions
            ],
        }


TransitionHook = Callable[[ModeTransition], None]


class Session:
    """Owns mode state and provider transmission visibility."""

    def __init__(self, state: SessionState | None = None, clock=time.monotonic):
        self.state = state or SessionState()
        self._clock = clock
        self._hooks: list[TransitionHook] = []

    def on_transition(self, hook: TransitionHook) -> None:
        self._hooks.append(hook)

    def can_transition(self, to: Mode) -> bool:
        return to in _TRANSITIONS.get(self.state.mode, set())

    def transition(self, to: Mode, reason: str = "voice") -> ModeTransition | None:
        if to is self.state.mode:
            return None
        if not self.can_transition(to):
            raise ValueError(f"illegal mode transition {self.state.mode.value} -> {to.value}")
        transition = ModeTransition(
            previous=self.state.mode,
            current=to,
            reason=reason,
            timestamp=self._clock(),
        )
        self.state.mode = to
        self.state.transitions.append(transition)
        if to is Mode.LISTEN_ONLY:
            self.set_provider_transmission("blocked")
        elif to is Mode.TEACHING:
            self.set_provider_transmission("sending")
        for hook in list(self._hooks):
            hook(transition)
        return transition

    def set_provider_transmission(self, value: str) -> None:
        allowed = {"idle", "sending", "receiving", "blocked"}
        if value not in allowed:
            raise ValueError(f"provider_transmission must be one of {sorted(allowed)}")
        self.state.provider_transmission = value

    def tools_allowed(self) -> bool:
        return not self.state.mode.blocks_tools

    def speak_allowed(self) -> bool:
        return not self.state.mode.is_silent

    def record_classroom_question(self) -> int:
        self.state.classroom_question_count += 1
        return self.state.classroom_question_count

    def snapshot(self) -> dict:
        return self.state.snapshot()

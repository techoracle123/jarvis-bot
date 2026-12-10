"""RAM-only transcript notes for listen-only mode.

In listen-only mode Adesuwa stays silent and blocks tools, but keeps
transcribing so the user can ask "what did you hear?". The notes live only in
memory: nothing is written to disk and nothing survives a restart. A bounded
recap is available on request and can be cleared by voice.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Iterator


@dataclass
class ListenNote:
    timestamp: float
    text: str
    kind: str = "final"  # "partial" | "final"
    speaker: str = "user"

    def as_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "text": self.text,
            "kind": self.kind,
            "speaker": self.speaker,
        }


class ListenNotes:
    """A bounded, non-persistent transcript buffer.

    ``max_items`` bounds memory; older entries are evicted. ``max_chars`` bounds
    a single entry. There is deliberately no ``save``/``load``/``persist``
    method: classroom speech must not be silently persisted.
    """

    def __init__(self, max_items: int = 50, max_chars: int = 2000, clock=time.monotonic):
        self.max_items = max(1, int(max_items))
        self.max_chars = max(1, int(max_chars))
        self._clock = clock
        self._notes: deque[ListenNote] = deque(maxlen=self.max_items)
        self._clears = 0

    def add(self, text: str, kind: str = "final", speaker: str = "user") -> ListenNote:
        cleaned = " ".join(str(text).split())
        if not cleaned:
            raise ValueError("empty transcript")
        note = ListenNote(
            timestamp=self._clock(),
            text=cleaned[: self.max_chars],
            kind=kind,
            speaker=speaker,
        )
        self._notes.append(note)
        return note

    def add_partial(self, text: str) -> ListenNote:
        return self.add(text, kind="partial")

    def recap(self, max_items: int = 12) -> str:
        """Return a bounded, human-readable recap of what was heard."""
        items = list(self._notes)[-max(1, int(max_items)) :]
        if not items:
            return "I have not heard anything yet."
        lines = []
        for n in items:
            prefix = "…" if n.kind == "partial" else ""
            lines.append(f"- {prefix}{n.text}")
        return "\n".join(lines)

    def clear(self) -> int:
        n = len(self._notes)
        self._notes.clear()
        self._clears += 1
        return n

    def __len__(self) -> int:
        return len(self._notes)

    def __iter__(self) -> Iterator[ListenNote]:
        return iter(self._notes)

    def is_empty(self) -> bool:
        return not self._notes

    @property
    def clears(self) -> int:
        return self._clears

    def to_list(self) -> list[dict]:
        """Snapshot for the UI. Not a persistence format."""
        return [n.as_dict() for n in self._notes]

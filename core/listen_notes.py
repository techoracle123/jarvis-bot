"""Explicit, expiring, process-local classroom notes (no storage or model call)."""
from collections import deque
from time import monotonic


class ListenNotes:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._items = deque(maxlen=12)
        self.clear()

    def clear(self):
        self._until = 0
        self._items.clear()

    def start(self):
        self.clear()
        self._until = self._clock() + 300

    def expire(self):
        if self._until and self._clock() >= self._until:
            self.clear()
            return True
        return False

    def add(self, text):
        self.expire()
        if self._until and text.strip():
            self._items.append(text.strip()[:350])

    def recap(self):
        self.expire()
        return '\n'.join(self._items)

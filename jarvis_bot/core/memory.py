"""Categorized, inspectable, deletable long-term memory.

Memory is stored as JSON under the user data directory (see
:func:`jarvis_bot.config.data_dir`) and is never committed to the repository.
Credentials and secrets are refused at insert time rather than silently
persisted.

Classroom speech captured in listen-only mode is *not* written here unless the
user explicitly asks to remember it and ``remember_classroom_speech`` is
enabled; :class:`~jarvis_bot.core.listen_notes.ListenNotes` is RAM-only.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable

from ..config import data_dir


class Category(Enum):
    PERSONAL = "personal"
    PREFERENCE = "preference"
    FACT = "fact"
    TASK = "task"
    CLASSROOM = "classroom"

    @classmethod
    def parse(cls, value: str) -> "Category":
        try:
            return cls(value.lower())
        except ValueError as exc:
            raise ValueError(f"unknown memory category: {value}") from exc


CATEGORIES = tuple(c.value for c in Category)

_SECRET_PATTERNS = (
    re.compile(r"\b(password|passwd|passphrase)\b", re.I),
    re.compile(r"\b(api[_\s-]?key|secret[_\s-]?key|access[_\s-]?token)\b", re.I),
    re.compile(r"\b(token|bearer)\s*[:=]", re.I),
    re.compile(r"\b\d{16}\b"),  # crude card-like run
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN-like
)


def looks_like_secret(text: str) -> bool:
    return any(p.search(text) for p in _SECRET_PATTERNS)


@dataclass
class MemoryItem:
    id: str
    category: str
    text: str
    created_at: float
    updated_at: float
    source: str = "user"
    tags: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict) -> "MemoryItem":
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex),
            category=str(raw.get("category") or Category.FACT.value),
            text=str(raw.get("text") or ""),
            created_at=float(raw.get("created_at") or time.time()),
            updated_at=float(raw.get("updated_at") or time.time()),
            source=str(raw.get("source") or "user"),
            tags=list(raw.get("tags") or []),
        )


class MemoryRejected(ValueError):
    pass


class MemoryStore:
    """Bounded, categorized memory with inspect/delete operations."""

    def __init__(
        self,
        path: Path | str | None = None,
        max_items: int = 500,
        max_chars: int = 4000,
        clock=time.time,
    ) -> None:
        self.path = Path(path) if path else data_dir() / "memories.json"
        self.max_items = max(1, int(max_items))
        self.max_chars = max(1, int(max_chars))
        self._clock = clock
        self._items: list[MemoryItem] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._items = []
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._items = []
            return
        if not isinstance(raw, list):
            self._items = []
            return
        self._items = [MemoryItem.from_dict(x) for x in raw if isinstance(x, dict)]

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps([i.as_dict() for i in self._items], indent=2), encoding="utf-8"
        )
        tmp.replace(self.path)
        return self.path

    def add(
        self,
        category: str | Category,
        text: str,
        source: str = "user",
        tags: Iterable[str] = (),
        allow_secret: bool = False,
    ) -> MemoryItem:
        cat = category.value if isinstance(category, Category) else str(category)
        Category.parse(cat)  # validate
        cleaned = " ".join(str(text).split())
        if not cleaned:
            raise ValueError("empty memory")
        if len(cleaned) > self.max_chars:
            raise ValueError(f"memory exceeds {self.max_chars} characters")
        if not allow_secret and looks_like_secret(cleaned):
            raise MemoryRejected(
                "refusing to store what looks like a credential; pass allow_secret=True to override"
            )
        now = self._clock()
        item = MemoryItem(
            id=uuid.uuid4().hex,
            category=cat,
            text=cleaned,
            created_at=now,
            updated_at=now,
            source=source,
            tags=sorted({str(t) for t in tags}),
        )
        self._items.append(item)
        self._items = self._items[-self.max_items :]
        return item

    def list(self, category: str | None = None) -> list[MemoryItem]:
        items = self._items
        if category:
            cat = category.value if isinstance(category, Category) else str(category)
            items = [i for i in items if i.category == cat]
        return list(reversed(items))

    def get(self, item_id: str) -> MemoryItem | None:
        for item in self._items:
            if item.id == item_id:
                return item
        return None

    def search(self, query: str, category: str | None = None) -> list[MemoryItem]:
        q = query.lower()
        return [i for i in self.list(category) if q in i.text.lower()]

    def delete(self, item_id: str) -> bool:
        before = len(self._items)
        self._items = [i for i in self._items if i.id != item_id]
        return len(self._items) < before

    def delete_where(self, category: str | None = None, query: str | None = None) -> int:
        keep = []
        removed = 0
        for item in self._items:
            drop = True
            if category and item.category != category:
                drop = False
            if query and query.lower() not in item.text.lower():
                drop = False
            if drop:
                removed += 1
            else:
                keep.append(item)
        self._items = keep
        return removed

    def clear(self) -> int:
        n = len(self._items)
        self._items.clear()
        return n

    def categories(self) -> dict[str, int]:
        out = {c.value: 0 for c in Category}
        for item in self._items:
            out[item.category] = out.get(item.category, 0) + 1
        return out

    def summary(self) -> str:
        counts = self.categories()
        parts = ", ".join(f"{k}: {v}" for k, v in counts.items() if v)
        return parts or "no memories"

    def __len__(self) -> int:
        return len(self._items)

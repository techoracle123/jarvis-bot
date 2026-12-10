"""News delivery, strictly opt-in.

Startup briefings never include news unless the user explicitly enabled it in
settings. ``fetch(force=True)`` is the path for "what's the news?" -- an
explicit request. The default provider is a small static list so the feature
works offline; a network provider can be plugged in without changing callers.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Iterable, Protocol

from ..config import Settings


@dataclass
class NewsItem:
    title: str
    source: str
    url: str = ""
    published_at: float = 0.0
    category: str = "general"

    def as_dict(self) -> dict:
        return asdict(self)


class NewsProvider(Protocol):
    def fetch(self, limit: int = 5) -> list[NewsItem]: ...


class StaticNewsProvider:
    """Offline sample headlines; clearly labelled, never presented as live."""

    name = "static-sample"

    def __init__(self, items: Iterable[NewsItem] | None = None):
        self._items = list(items) if items else [
            NewsItem(
                "Sample headline: Adesuwa news is opt-in",
                "adesuwa-local",
                category="meta",
                published_at=time.time(),
            ),
            NewsItem(
                "Configure a news provider to see real headlines",
                "adesuwa-local",
                category="meta",
                published_at=time.time(),
            ),
        ]

    def fetch(self, limit: int = 5) -> list[NewsItem]:
        return self._items[: max(1, int(limit))]


class NewsService:
    def __init__(self, provider: NewsProvider | None = None, settings: Settings | None = None):
        self.provider = provider or StaticNewsProvider()
        self.settings = settings or Settings()

    def available(self) -> bool:
        return bool(self.settings.news_enabled)

    def fetch(self, force: bool = False, limit: int = 5) -> list[NewsItem]:
        """Fetch news. Refuses unless enabled or explicitly forced."""
        if not force and not self.available():
            return []
        return self.provider.fetch(limit=limit)

    def startup_briefing(self, limit: int = 5) -> tuple[str, list[NewsItem]]:
        """Return (briefing_text, items). No news unless explicitly enabled."""
        if not self.available():
            return ("Startup briefing: news is disabled. Say 'news' to hear it on request.", [])
        items = self.fetch(limit=limit)
        text = "Startup briefing. " + " ".join(i.title for i in items)
        return (text, items)

    def enable(self) -> None:
        self.settings.news_enabled = True

    def disable(self) -> None:
        self.settings.news_enabled = False

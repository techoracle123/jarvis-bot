"""Application settings and persistence.

Settings live in a JSON file under the user's config directory. Personal
memory and runtime state are stored separately (see :mod:`jarvis_bot.core.memory`)
and are never written here.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

APP_NAME = "Adesuwa"

VALID_SENSITIVITIES = ("fast", "normal", "slow")
VALID_CENTREPIECES = ("face", "arc_reactor", "deck_core")
VALID_THEMES = ("dark", "hud", "minimal")


@dataclass
class Settings:
    """Persisted user preferences.

    ``news_enabled`` defaults to ``False`` on a fresh install: startup briefings
    never volunteer news unless the user asks for it or explicitly enables it.
    """

    interruption_sensitivity: str = "fast"
    news_enabled: bool = False
    listen_only_on_start: bool = False
    provider_transmission_visible: bool = True
    floating_hologram: bool = True
    centrepiece: str = "face"
    theme: str = "dark"
    sample_rate: int = 16000
    frame_ms: int = 30
    mic_device: str | None = None
    output_device: str | None = None
    tts_voice: str | None = None
    stt_language: str = "en-US"
    stt_model_path: str | None = None
    trading_symbol: str = "BTC-USD"
    project_builder_max_steps: int = 25
    project_builder_max_file_bytes: int = 2_000_000
    remember_classroom_speech: bool = False
    diagnostics_on_start: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> list[str]:
        """Return a list of human-readable problems with the current values."""
        problems: list[str] = []
        if self.interruption_sensitivity not in VALID_SENSITIVITIES:
            problems.append(
                f"interruption_sensitivity must be one of {VALID_SENSITIVITIES}"
            )
        if self.centrepiece not in VALID_CENTREPIECES:
            problems.append(f"centrepiece must be one of {VALID_CENTREPIECES}")
        if self.theme not in VALID_THEMES:
            problems.append(f"theme must be one of {VALID_THEMES}")
        if self.sample_rate <= 0:
            problems.append("sample_rate must be positive")
        if self.frame_ms <= 0:
            problems.append("frame_ms must be positive")
        if self.project_builder_max_steps <= 0:
            problems.append("project_builder_max_steps must be positive")
        if self.project_builder_max_file_bytes <= 0:
            problems.append("project_builder_max_file_bytes must be positive")
        return problems

    def normalized(self) -> "Settings":
        """Return a copy with invalid enum values replaced by safe defaults."""
        s = Settings(**asdict(self))
        if s.interruption_sensitivity not in VALID_SENSITIVITIES:
            s.interruption_sensitivity = "fast"
        if s.centrepiece not in VALID_CENTREPIECES:
            s.centrepiece = "face"
        if s.theme not in VALID_THEMES:
            s.theme = "dark"
        return s


def config_dir() -> Path:
    """Return the per-user config directory, creating it if needed."""
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        root = Path(base)
    else:
        root = Path.home() / ".config"
    path = root / APP_NAME.lower()
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return config_dir() / "settings.json"


def data_dir() -> Path:
    """Return the per-user data directory used for memories and runtime state."""
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        root = Path(base)
    else:
        root = Path.home() / ".local" / "share"
    path = root / APP_NAME.lower()
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_settings() -> Settings:
    return Settings()


def load_settings(path: Path | str | None = None) -> Settings:
    """Load settings, falling back to defaults for missing/invalid fields.

    A fresh install (no file) yields defaults, which include ``news_enabled =
    False`` and ``interruption_sensitivity = "fast"``.
    """
    p = Path(path) if path else config_path()
    if not p.exists():
        return default_settings()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_settings()
    if not isinstance(raw, dict):
        return default_settings()
    known = {f for f in Settings.__dataclass_fields__}
    data = {k: v for k, v in raw.items() if k in known}
    settings = Settings(**data)
    return settings.normalized()


def save_settings(settings: Settings, path: Path | str | None = None) -> Path:
    """Persist settings to disk atomically enough for a single-user app."""
    problems = settings.validate()
    if problems:
        raise ValueError("; ".join(problems))
    p = Path(path) if path else config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(
        json.dumps(asdict(settings), indent=2, sort_keys=True), encoding="utf-8"
    )
    os.replace(tmp, p)
    return p


def is_news_enabled(settings: Settings) -> bool:
    """News is opt-in only; this is the single source of truth."""
    return bool(settings.news_enabled)

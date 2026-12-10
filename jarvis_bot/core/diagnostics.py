"""Diagnostics collection.

Gathers environment and configuration facts for the UI and for bug reports.
The report never includes credentials, tokens, or memory contents.
"""

from __future__ import annotations

import importlib
import platform
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .. import __version__
from ..config import Settings
from .audio_input import diagnose_audio_path


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class DiagnosticsReport:
    generated_at: float
    app_version: str
    python: str
    platform: str
    qt: dict
    audio: dict
    settings: dict
    checks: list[Check] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "generated_at": self.generated_at,
            "app_version": self.app_version,
            "python": self.python,
            "platform": self.platform,
            "qt": self.qt,
            "audio": self.audio,
            "settings": self.settings,
            "checks": [c.as_dict() for c in self.checks],
            "notes": self.notes,
        }

    def render_text(self) -> str:
        lines = [
            f"Adesuwa diagnostics ({time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.generated_at))})",
            f"  app version: {self.app_version}",
            f"  python: {self.python}",
            f"  platform: {self.platform}",
            f"  qt: {self.qt.get('status')} {self.qt.get('version') or ''}".rstrip(),
            f"  audio backend: {self.audio.get('backend')}",
            f"  interruption sensitivity: {self.settings.get('interruption_sensitivity')}",
            f"  news enabled: {self.settings.get('news_enabled')}",
            f"  centrepiece: {self.settings.get('centrepiece')}",
        ]
        for c in self.checks:
            lines.append(f"  [{'ok' if c.ok else 'FAIL'}] {c.name}: {c.detail}")
        for note in self.notes:
            lines.append(f"  note: {note}")
        return "\n".join(lines)


def _check_module(name: str) -> Check:
    try:
        module = importlib.import_module(name)
        version = getattr(module, "QT_VERSION_STR", None) or getattr(module, "__version__", "")
        return Check(name, True, str(version))
    except Exception as exc:  # noqa: BLE001
        return Check(name, False, f"{type(exc).__name__}: {exc}")


def _qt_info() -> dict:
    info: dict[str, Any] = {"status": "unavailable", "version": None, "notes": []}
    try:
        from PyQt6 import QtCore  # type: ignore

        info["version"] = QtCore.QT_VERSION_STR
        info["status"] = "core-available"
    except Exception as exc:  # noqa: BLE001
        info["notes"].append(f"QtCore unavailable: {exc}")
        return info
    try:
        importlib.import_module("PyQt6.QtGui")
        info["status"] = "gui-available"
    except Exception as exc:  # noqa: BLE001
        info["notes"].append(f"QtGui unavailable: {exc}")
    try:
        importlib.import_module("PyQt6.QtWidgets")
        info["status"] = "widgets-available"
    except Exception as exc:  # noqa: BLE001
        info["notes"].append(f"QtWidgets unavailable: {exc}")
    return info


def _safe_settings(settings: Settings | None) -> dict:
    if settings is None:
        settings = Settings()
    return {
        "interruption_sensitivity": settings.interruption_sensitivity,
        "news_enabled": settings.news_enabled,
        "listen_only_on_start": settings.listen_only_on_start,
        "provider_transmission_visible": settings.provider_transmission_visible,
        "centrepiece": settings.centrepiece,
        "theme": settings.theme,
        "sample_rate": settings.sample_rate,
        "frame_ms": settings.frame_ms,
        "remember_classroom_speech": settings.remember_classroom_speech,
        "project_builder_max_steps": settings.project_builder_max_steps,
    }


def collect_diagnostics(settings: Settings | None = None, session=None) -> DiagnosticsReport:
    checks: list[Check] = []
    checks.append(_check_module("PyQt6.QtCore"))
    checks.append(_check_module("sounddevice"))
    checks.append(_check_module("pyaudio"))
    checks.append(_check_module("numpy"))
    checks.append(_check_module("vosk"))
    checks.append(Check("core-imports", True, "core package imports"))
    checks.append(
        Check(
            "stt-provider",
            True,
            "vosk available" if _check_module("vosk").ok else "no STT provider installed (voice commands disabled)",
        )
    )
    notes: list[str] = []
    audio = diagnose_audio_path(settings)
    if audio.backend == "unavailable":
        notes.append(
            "No capture backend/devices detected. Live microphone verification "
            "was not possible on this machine; interruption logic is covered by "
            "unit tests using a synthetic source."
        )
    if _qt_info().get("status") != "widgets-available":
        notes.append(
            "QtWidgets/QtGui could not be loaded, so the floating hologram and "
            "main HUD were not runtime-tested in this environment."
        )
    return DiagnosticsReport(
        generated_at=time.time(),
        app_version=__version__,
        python=sys.version.split()[0],
        platform=platform.platform(),
        qt=_qt_info(),
        audio=audio.as_dict(),
        settings=_safe_settings(settings),
        checks=checks,
        notes=notes,
    )

"""HUD colour themes shared by the main window and the floating hologram."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtGui import QColor


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    panel: str
    accent: str
    accent2: str
    text: str
    muted: str
    ok: str
    warn: str
    danger: str
    skin: str
    hair: str
    lip: str
    eye: str

    def qcolor(self, name: str) -> QColor:
        return QColor(getattr(self, name))


PALETTES = {
    "dark": Palette(
        name="dark",
        bg="#0a0e14",
        panel="#111824",
        accent="#38e1ff",
        accent2="#7c5cff",
        text="#e6f4ff",
        muted="#7c8aa0",
        ok="#3ddc97",
        warn="#ffcc66",
        danger="#ff6b81",
        skin="#f0c6a2",
        hair="#241a1a",
        lip="#c95f7a",
        eye="#2f6f7f",
    ),
    "hud": Palette(
        name="hud",
        bg="#04121a",
        panel="#07212e",
        accent="#00f0ff",
        accent2="#ff9f1c",
        text="#d8fbff",
        muted="#5f93a3",
        ok="#2effa8",
        warn="#ffd166",
        danger="#ff4d6d",
        skin="#f3cba6",
        hair="#12100f",
        lip="#d16b86",
        eye="#1f8f8f",
    ),
    "minimal": Palette(
        name="minimal",
        bg="#101010",
        panel="#1a1a1a",
        accent="#e0e0e0",
        accent2="#9a9a9a",
        text="#f5f5f5",
        muted="#8a8a8a",
        ok="#7bd88f",
        warn="#e5c07b",
        danger="#e06c75",
        skin="#e8c39e",
        hair="#2b2b2b",
        lip="#b56b78",
        eye="#4a4a4a",
    ),
}


def get_palette(name: str) -> Palette:
    return PALETTES.get(name, PALETTES["dark"])


def themes() -> list[str]:
    return list(PALETTES)

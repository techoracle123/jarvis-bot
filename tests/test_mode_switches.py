"""Mode switches must move state, not just announce it.

The complaint this guards: "switch to teaching mode" was parsed to nothing, so
the assistant said it had switched and the button never moved; trading mode had
a real toggle but its overlay painted over the header switches. Both are UI
wiring, which cannot be exercised without a display — so the wiring is checked
statically, the way tests/test_qt_constructor_guards.py does for Qt calls that
crash at paint time.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent


def _tree(relative: str) -> ast.Module:
    return ast.parse((BASE / relative).read_text(encoding="utf-8", errors="replace"))


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {node.name: node for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _parses(source: str, tree: ast.Module) -> None:
    assert source.strip(), "empty source"


def test_every_mode_command_is_parsed_from_plain_speech():
    from core.voice_commands import parse_voice_command
    cases = {
        "switch to teaching mode": "teaching_mode_on",
        "switch to teach mode": "teaching_mode_on",
        "teach mode on": "teaching_mode_on",
        "let's teach": "teaching_mode_on",
        "switch out of teaching mode": "teaching_mode_off",
        "teach mode off": "teaching_mode_off",
        "switch to listen only mode": "listen_only_on",
        "switch to quiet listening": "listen_only_on",
        "go quiet": "listen_only_on",
        "exit quiet listening": "resume_output",
        "switch out of listening mode": "resume_output",
        "go to sleep": "sleep",
        "you can sleep now": "sleep",
        "wake up": "wake_up",
        "what mode are you in": "diagnostics",
    }
    for phrase, expected in cases.items():
        command = parse_voice_command(phrase)
        assert command is not None, f"{phrase!r} was not recognised at all"
        assert command.action == expected, f"{phrase!r} → {command.action}, expected {expected}"


def test_sleep_is_not_a_microphone_mute():
    """Sleep must keep listening, or "wake up" can never be heard."""
    from core.voice_commands import parse_voice_command
    assert parse_voice_command("go to sleep").action == "sleep"
    assert parse_voice_command("go to sleep").action != "mute_mic"


def test_teaching_toggle_routes_through_the_same_state_path_as_a_voice_command():
    """The header button must not merely announce — it must flip the flag."""
    tree = _tree("main.py")
    fn = _functions(tree)["_toggle_teaching_mode"]
    calls = [ast.unparse(node.func) for node in ast.walk(fn) if isinstance(node, ast.Call)]
    assert any("_handle_voice_command" in call for call in calls), calls


def test_teaching_on_actually_sets_the_mode_flag():
    """The flags are written back from the transition, not merely computed."""
    tree = _tree("main.py")
    fn = _functions(tree)["_apply_mode_action"]
    assigns = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute):
                    assigns.append(target.attr)
    for flag in ("_teaching_mode", "_listen_only", "_sleeping"):
        assert flag in assigns, f"{flag} is never written back from the transition"


def test_sleep_and_wake_write_their_flag():
    tree = _tree("main.py")
    fn = _functions(tree)["_apply_mode_action"]
    assigns = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute):
                    assigns.append(target.attr)
    assert "_sleeping" in assigns


def test_header_teach_button_shows_its_state():
    source = (BASE / "gui" / "window.py").read_text(encoding="utf-8")
    assert "TEACH · ON" in source, "teaching switch does not display an ON state"
    assert "TEACH MODE" not in source, "the old label read as an announcement"


def test_trading_overlay_is_inset_below_the_header():
    source = (BASE / "gui" / "overlays.py").read_text(encoding="utf-8")
    assert "HEADER_H = 58" in source
    assert "setGeometry(0, top" in source, "overlay still draws over the header bar"


def test_sleep_reaches_the_floating_face_palette():
    source = (BASE / "gui" / "floating_face.py").read_text(encoding="utf-8")
    assert "SLEEPING" in source


def test_mode_state_is_published_to_the_panel():
    tree = _tree("main.py")
    fn = _functions(tree)["_publish_mode_state"]
    attrs = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript):
                    attrs.append(ast.unparse(target))
    for key in ("sleeping", "teaching", "listen_only", "trading"):
        assert any(key in item.replace("'", '"') for item in attrs), f"{key} is not published"

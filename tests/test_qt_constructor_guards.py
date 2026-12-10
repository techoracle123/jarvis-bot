"""Static guards for the Qt calls that crash at runtime, not at import.

Why this file exists
--------------------
`QColor(C.PRI, 0)` is valid Python, valid syntax, and passes every compile
check — then raises `TypeError: arguments did not match any overloaded call` the
first time that paint routine runs. That is exactly what shipped in the
trading-mode overlay: the app started fine and died the moment someone said
"switch to trading mode".

PyQt6 overloads are not checkable without a display, so the only place to catch
this is the source. These are narrow, deliberate checks for the two shapes that
have already caused real crashes, not a general linter.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
ROOTS = ("gui", "core", "actions", "memory", "trading", "providers",
         "dashboard", "tools")


def _sources():
    for root in ROOTS:
        for path in sorted((BASE / root).glob("*.py")):
            try:
                yield path, path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue


def _calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = (func.attr if isinstance(func, ast.Attribute)
                    else func.id if isinstance(func, ast.Name) else "")
            yield name, node


def _findings():
    found = []
    for path, source in _sources():
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for name, node in _calls(tree):
            args = node.args
            if name == "QColor":
                # QColor("#rrggbb") is fine; QColor("#rrggbb", 0) is not.
                if len(args) >= 2:
                    first = args[0]
                    if (isinstance(first, ast.Constant) and isinstance(first.value, str)) \
                            or isinstance(first, ast.Attribute):
                        found.append(
                            f"{path.relative_to(BASE)}:{node.lineno} — "
                            f"QColor() with {len(args)} arguments and a non-RGB first argument. "
                            f"Use gui.style.with_alpha(colour, 0.0-1.0) to add alpha.")
                # QColor(r, g, b) takes ints; a float raises at paint time.
                if len(args) >= 3:
                    for arg in args[:3]:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, float):
                            found.append(
                                f"{path.relative_to(BASE)}:{node.lineno} — "
                                f"QColor() with a float component; the RGB overload needs ints.")
                if len(args) > 4:
                    found.append(
                        f"{path.relative_to(BASE)}:{node.lineno} — "
                        f"QColor() with {len(args)} arguments; the maximum is (r, g, b, a).")
            if name == "drawEllipse" and len(args) == 4:
                for arg in args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, float):
                        found.append(
                            f"{path.relative_to(BASE)}:{node.lineno} — "
                            f"drawEllipse() with 4 arguments takes ints; wrap each in int().")
    return found


def test_no_invalid_qcolor_or_drawellipse_calls():
    findings = _findings()
    assert not findings, (
        "Qt calls that raise TypeError at paint time:\n  " + "\n  ".join(findings)
    )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))

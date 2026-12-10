"""A second module-level `def foreground_pid()` replaced the cross-platform one.

`core/screenview.py` had two definitions of `foreground_pid()`. Python keeps the
last, so the Windows-only body won on every platform: on Linux and mac it hit
`if _OS != "windows": return 0`, and `_self_has_keyboard()` in core/screenact.py
could therefore never be true. The screen agent lost its "do not type into my
own window" guard everywhere except Windows, with nothing in the tests to see it.

The override is now inside a platform guard. These tests pin both the wiring and
the behaviour, without needing a display.
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path
from unittest import mock

from core import screenview

BASE = Path(__file__).resolve().parent.parent


def _tree() -> ast.Module:
    return ast.parse((BASE / "core" / "screenview.py").read_text(encoding="utf-8"))


def _module_level_functions(tree: ast.Module) -> list[ast.FunctionDef]:
    return [n for n in tree.body if isinstance(n, ast.FunctionDef)]


class ForegroundPidTests(unittest.TestCase):
    def test_only_one_unconditional_definition(self):
        names = [n.name for n in _module_level_functions(_tree())]
        self.assertEqual(names.count("foreground_pid"), 1,
                         "a second module-level foreground_pid() shadows the first")

    def test_the_override_is_inside_a_windows_guard(self):
        tree = _tree()
        guarded = [n for n in ast.walk(tree)
                   if isinstance(n, ast.If)
                   and ast.unparse(n.test).replace(" ", "") in
                   ("_OS==\"windows\"", "_OS==\'windows\'")]
        inner = [f.name for block in guarded for f in block.body
                 if isinstance(f, ast.FunctionDef)]
        self.assertIn("foreground_pid", inner,
                      "the Windows override must be guarded by `if _OS == \"windows\"`")

    def test_on_linux_the_dispatcher_is_used_not_a_hard_zero(self):
        with mock.patch.object(screenview, "_OS", "linux"), \
                mock.patch.object(screenview, "_x11_active_pid", return_value=4321), \
                mock.patch.object(screenview, "_foreground", return_value=("", "", 0, None)):
            self.assertEqual(screenview.foreground_pid(), 4321)

    def test_on_linux_a_failed_x11_probe_falls_back_to_the_generic_reader(self):
        with mock.patch.object(screenview, "_OS", "linux"), \
                mock.patch.object(screenview, "_x11_active_pid", return_value=0), \
                mock.patch.object(screenview, "_foreground", return_value=("", "", 777, None)):
            self.assertEqual(screenview.foreground_pid(), 777)

    def test_on_windows_the_direct_user32_read_is_used(self):
        """The override only exists if the module was imported on Windows.

        `_OS` is read at import time, so patching it afterwards changes which
        body the dispatcher takes but cannot create the guarded definition. The
        module is re-imported under a patched `platform.system` and restored
        afterwards, so this cannot leak into any other test.
        """
        import importlib
        import platform

        fake = mock.MagicMock()
        fake.GetForegroundWindow.return_value = 1
        # `ref` is ctypes.byref(pid); the real API writes through it, so the
        # object it points at is what has to change.
        fake.GetWindowThreadProcessId = lambda _h, ref: setattr(ref._obj, "value", 4242) or 1
        real = platform.system
        try:
            platform.system = lambda: "Windows"
            with mock.patch("ctypes.WinDLL", return_value=fake, create=True):
                win = importlib.reload(screenview)
                self.assertEqual(win.foreground_pid(), 4242)
        finally:
            platform.system = real
            importlib.reload(screenview)


if __name__ == "__main__":
    unittest.main()

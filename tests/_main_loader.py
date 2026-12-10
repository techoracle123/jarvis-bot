"""Import `main.py`, stubbing only what cannot exist on a headless machine.

`main.py` imports PortAudio, the Gemini SDK and Qt at module level. On the
user's machine all three are present and the real modules load. In this sandbox
none of them are, so placeholder modules are installed *only* when the real
import fails — the code under test is always the real source.
"""
from __future__ import annotations

import importlib
import sys
import types

_STUBBED = {"sounddevice", "google", "google.genai", "ui"}


def load_main():
    try:
        return importlib.import_module("main")
    except ModuleNotFoundError as exc:
        if (exc.name or "") not in _STUBBED:
            raise
    return _load_with_stubs()


def _load_with_stubs():
    stubs: dict[str, types.ModuleType] = {}

    sounddevice = types.ModuleType("sounddevice")

    class _Stream:
        def __init__(self, *args, **kwargs):
            pass

    sounddevice.Stream = _Stream
    sounddevice.InputStream = _Stream
    sounddevice.OutputStream = _Stream
    sounddevice.query_devices = lambda *a, **k: []
    stubs["sounddevice"] = sounddevice

    google = types.ModuleType("google")
    genai = types.ModuleType("google.genai")

    class _Types:
        def __getattr__(self, name):
            return type(name, (), {})

    genai.types = _Types()
    stubs["google"] = google
    stubs["google.genai"] = genai

    ui = types.ModuleType("ui")
    ui.JarvisUI = type("JarvisUI", (), {})
    stubs["ui"] = ui

    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        return importlib.import_module("main")
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

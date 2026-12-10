"""Drive the real mode switches on the real session class.

`tests/test_mode_state.py` tests the transitions in isolation; this file tests
that `main.JarvisLive` actually applies them. `main.py` imports Qt, PortAudio and
the Gemini SDK at module level, none of which exist in this sandbox, so the
import is attempted normally first and stubbed only when the real module is
missing. On the user's machine the real modules load and nothing is stubbed.

The session is built with `object.__new__` rather than `__init__`: constructing
it needs a live UI object, a config file and an audio device. Only the attributes
the mode path touches are set.
"""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from unittest import mock


def _load_main():
    try:
        return importlib.import_module("main")
    except ModuleNotFoundError as exc:
        missing = exc.name or ""
        if missing not in {"sounddevice", "google", "google.genai", "ui"}:
            raise
    return _load_main_with_stubs()


def _load_main_with_stubs():
    """Import main.py with placeholder hardware/Qt modules."""
    stubs = {}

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


main = _load_main()
JarvisLive = main.JarvisLive
VoiceCommand = main.VoiceCommand


class _UI:
    def __init__(self):
        self.teaching = []
        self.listen_only = []
        self.states = []
        self.logs = []
        self.published = []

    def set_teaching_mode(self, enabled):
        self.teaching.append(bool(enabled))

    def set_listen_only_mode(self, enabled):
        self.listen_only.append(bool(enabled))

    def set_state(self, state):
        self.states.append(state)

    def set_mode_state(self, state):
        self.published.append(dict(state))

    def write_log(self, text):
        self.logs.append(text)


def _session(ui):
    session = object.__new__(JarvisLive)
    session.ui = ui
    session._asst_name = "Adesuwa"
    session._teaching_mode = False
    session._listen_only = False
    session._sleeping = False
    session._engine = None
    session.out_queue = None
    session._quiet_turn = False
    session._quiet_until = 0.0
    session._mode_state = {}
    session._trading_mode = False
    session._barge_diag = {}
    session._voice_mute_generation = 0
    session._voice_mute_task = None
    # Audio work is not under test here; record that it was asked for.
    session.silenced = []
    session._silence_playback = lambda: session.silenced.append(True)
    return session


class TeachingToggleTests(unittest.TestCase):
    def setUp(self):
        self.ui = _UI()
        self.session = _session(self.ui)
        _patcher = mock.patch("memory.config_manager.update_config")
        self.addCleanup(_patcher.stop)
        self.saved = _patcher.start()

    def _toggle(self, phrase_action):
        self.session._handle_voice_command(VoiceCommand(phrase_action))

    def test_the_button_path_actually_flips_the_flag(self):
        self.assertFalse(self.session._teaching_mode)
        self._toggle("teaching_mode_on")
        self.assertTrue(self.session._teaching_mode, "the flag never moved")

    def test_the_ui_is_told(self):
        self._toggle("teaching_mode_on")
        self.assertEqual(self.ui.teaching, [True])

    def test_the_preference_is_persisted(self):
        self._toggle("teaching_mode_on")
        self.saved.assert_called_once_with(teaching_mode=True)

    def test_turning_it_off_flips_it_back_and_persists_that(self):
        self._toggle("teaching_mode_on")
        self._toggle("teaching_mode_off")
        self.assertFalse(self.session._teaching_mode)
        self.assertEqual(self.ui.teaching, [True, False])
        self.assertEqual(self.saved.call_args_list[-1], mock.call(teaching_mode=False))

    def test_a_control_message_is_queued_for_the_model(self):
        queue = []
        self.session.out_queue = mock.Mock()
        self.session.out_queue.put_nowait.side_effect = queue.append
        self._toggle("teaching_mode_on")
        self.assertTrue(queue, "no control text was queued")
        payload = queue[0]
        self.assertIn("control_text", payload)
        self.assertIn("Teaching mode is now ON", payload["control_text"])

    def test_the_log_explains_what_just_happened(self):
        self._toggle("teaching_mode_on")
        self.assertTrue(any("Teaching mode is on" in line for line in self.ui.logs))

    def test_the_status_panel_is_published_the_new_state(self):
        self._toggle("teaching_mode_on")
        self.assertTrue(self.ui.published, "the panel was never told")
        self.assertTrue(self.ui.published[-1]["teaching"])
        self.assertEqual(self.ui.published[-1]["last_command"], "teaching_mode_on")


class SleepAndListenOnlyTests(unittest.TestCase):
    def setUp(self):
        self.ui = _UI()
        self.session = _session(self.ui)

    def _toggle(self, action):
        self.session._handle_voice_command(VoiceCommand(action))

    def test_sleep_keeps_listening_so_wake_up_can_be_heard(self):
        self._toggle("sleep")
        self.assertTrue(self.session._sleeping)
        self.assertTrue(self.session._listen_only)

    def test_wake_up_restores_both(self):
        self._toggle("sleep")
        self._toggle("wake_up")
        self.assertFalse(self.session._sleeping)
        self.assertFalse(self.session._listen_only)
        self.assertIn("LISTENING", self.ui.states)

    def test_listen_only_quiets_the_turn_and_silences_audio(self):
        self._toggle("listen_only_on")
        self.assertTrue(self.session._listen_only)
        self.assertTrue(self.session._quiet_turn)
        self.assertEqual(self.session.silenced, [True])

    def test_resume_clears_the_timed_quiet(self):
        self.session._quiet_until = 12345.0
        self.session._quiet_turn = True
        self._toggle("resume_output")
        self.assertEqual(self.session._quiet_until, 0.0)
        self.assertFalse(self.session._quiet_turn)

    def test_sleep_does_not_change_teaching_mode(self):
        self.session._teaching_mode = True
        self._toggle("sleep")
        self.assertTrue(self.session._teaching_mode)


class DiagnosticsTests(unittest.TestCase):
    def test_diagnostics_reports_every_mode(self):
        session = _session(_UI())
        session._mode_state = {"teaching": True, "listen_only": False,
                               "sleeping": True, "trading": False,
                               "sensitivity": "fast", "last_verdict": "",
                               "last_command": ""}
        spoken = []
        session.speak = spoken.append
        session._apply_voice_command(VoiceCommand("diagnostics"))
        text = spoken[0]
        for phrase in ("Teaching mode is on", "quiet listening is off",
                       "I am asleep", "trading mode is off", "interrupt sensitivity is fast"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()

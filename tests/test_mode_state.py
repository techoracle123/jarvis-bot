"""Mode switches must move state, not announce it.

These tests drive `core.mode_state` directly. The earlier versions of this file
were static AST scans of `main.py`, which can prove a flag is assigned but not
that applying an action changes it. `main.py` cannot be imported in this
environment (it needs Qt, sounddevice and the Gemini SDK), so the transitions
live in a module with no such dependencies and are exercised here for real.
"""
from __future__ import annotations

import unittest

from core import mode_state


class TeachingModeTests(unittest.TestCase):
    def setUp(self):
        self.state = mode_state.new_state()

    def test_turning_teaching_on_flips_the_flag(self):
        transition = mode_state.apply(self.state, mode_state.TEACHING_ON)
        self.assertTrue(self.state["teaching"])
        self.assertTrue(transition.changed)

    def test_turning_it_off_flips_it_back(self):
        mode_state.apply(self.state, mode_state.TEACHING_ON)
        transition = mode_state.apply(self.state, mode_state.TEACHING_OFF)
        self.assertFalse(self.state["teaching"])
        self.assertTrue(transition.changed)

    def test_a_repeated_switch_reports_that_nothing_changed(self):
        mode_state.apply(self.state, mode_state.TEACHING_ON)
        transition = mode_state.apply(self.state, mode_state.TEACHING_ON)
        self.assertTrue(self.state["teaching"])
        self.assertFalse(transition.changed)

    def test_the_on_instruction_tells_the_model_to_ignore_classroom_speech(self):
        transition = mode_state.apply(self.state, mode_state.TEACHING_ON,
                                      assistant_name="adesuwa")
        self.assertIsNotNone(transition.control_text)
        self.assertIn("NOT A QUESTION", transition.control_text)
        self.assertIn("must not answer it", transition.control_text)
        self.assertIn("adesuwa", transition.control_text)

    def test_the_off_instruction_returns_to_the_normal_style(self):
        transition = mode_state.apply(self.state, mode_state.TEACHING_OFF)
        self.assertIsNotNone(transition.control_text)
        self.assertIn("Teaching mode is now OFF", transition.control_text)

    def test_teaching_mode_is_not_a_personality_change(self):
        """It filters which speech is answered; it does not become a persona."""
        transition = mode_state.apply(self.state, mode_state.TEACHING_ON)
        self.assertNotIn("you are now a teacher", transition.control_text.lower())


class QuietListeningTests(unittest.TestCase):
    def setUp(self):
        self.state = mode_state.new_state()

    def test_listen_only_silences_playback_and_quiets_the_turn(self):
        transition = mode_state.apply(self.state, mode_state.LISTEN_ONLY_ON)
        self.assertTrue(self.state["listen_only"])
        self.assertTrue(transition.silence)
        self.assertTrue(transition.quiet_turn)

    def test_resume_clears_listen_only(self):
        mode_state.apply(self.state, mode_state.LISTEN_ONLY_ON)
        transition = mode_state.apply(self.state, mode_state.RESUME_OUTPUT)
        self.assertFalse(self.state["listen_only"])
        self.assertTrue(transition.changed)

    def test_resume_when_not_listening_only_says_so_without_claiming_a_change(self):
        transition = mode_state.apply(self.state, mode_state.RESUME_OUTPUT)
        self.assertFalse(self.state["listen_only"])
        self.assertFalse(transition.changed)


class SleepTests(unittest.TestCase):
    def setUp(self):
        self.state = mode_state.new_state()

    def test_sleep_keeps_listening(self):
        """Mute would make 'wake up' impossible to hear."""
        mode_state.apply(self.state, mode_state.SLEEP)
        self.assertTrue(self.state["sleeping"])
        self.assertTrue(self.state["listen_only"])

    def test_sleep_is_not_a_microphone_mute(self):
        transition = mode_state.apply(self.state, mode_state.SLEEP)
        self.assertNotIn("mute", transition.note.lower())
        self.assertIn("still listening", transition.note)

    def test_wake_up_clears_both_sleep_and_quiet_listening(self):
        mode_state.apply(self.state, mode_state.SLEEP)
        transition = mode_state.apply(self.state, mode_state.WAKE_UP)
        self.assertFalse(self.state["sleeping"])
        self.assertFalse(self.state["listen_only"])
        self.assertTrue(transition.changed)

    def test_wake_up_while_already_awake_is_not_a_change(self):
        transition = mode_state.apply(self.state, mode_state.WAKE_UP)
        self.assertFalse(transition.changed)

    def test_sleep_does_not_touch_teaching_mode(self):
        mode_state.apply(self.state, mode_state.TEACHING_ON)
        mode_state.apply(self.state, mode_state.SLEEP)
        self.assertTrue(self.state["teaching"])


class RoutingTests(unittest.TestCase):
    def test_every_action_main_routes_is_handled(self):
        """A new mode action added to the module must be routed by main.py."""
        import ast
        from pathlib import Path

        source = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        assigned = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "_MODE_ACTIONS":
                        value = node.value
                        elements = value.args[0].elts if isinstance(value, ast.Call) else value.elts
                        assigned = {ast.unparse(elt) for elt in elements}
        self.assertTrue(assigned, "main.py no longer defines _MODE_ACTIONS")
        # The module's constants are UPPER_CASE names holding lowercase values.
        names = {value: name for name, value in vars(mode_state).items()
                 if name.isupper() and isinstance(value, str)}
        actions = (mode_state.TEACHING_ON, mode_state.TEACHING_OFF,
                   mode_state.LISTEN_ONLY_ON, mode_state.RESUME_OUTPUT,
                   mode_state.SLEEP, mode_state.WAKE_UP)
        for action in actions:
            self.assertIn(f"mode_state.{names[action]}", assigned,
                          f"{action} is not routed by main.py")

    def test_an_unknown_action_is_a_no_op(self):
        state = mode_state.new_state()
        transition = mode_state.apply(state, "trading_mode_on")
        self.assertFalse(transition.changed)
        self.assertEqual(state, mode_state.new_state())


if __name__ == "__main__":
    unittest.main()

"""Nothing unprompted is said until the user says yes.

The complaint behind this: the assistant "just starts spewing" notifications
nobody asked for. The gate is the fix, and these tests pin its three properties —
an offer is not the content, a no costs nothing and is forgotten, and a yes is
never delivered twice.
"""
from __future__ import annotations

import unittest
from unittest import mock

from core import announce
from memory import config_manager as cm


class _UI:
    """Records what the interface was asked to do."""

    def __init__(self):
        self.shown = []
        self.hidden = 0
        self.questions = []

    def show(self, title, detail):
        self.shown.append((title, detail))

    def hide(self):
        self.hidden += 1

    def ask(self, text):
        self.questions.append(text)

    def log(self, text):
        pass


class AnnounceTests(unittest.TestCase):
    def setUp(self):
        announce.clear()
        announce.bind(show=None, hide=None, ask=None, log=None)
        self.ui = _UI()
        announce.bind(show=self.ui.show, hide=self.ui.hide,
                      ask=self.ui.ask, log=self.ui.log)
        self.deliveries = []
        self.deliver = lambda: self.deliveries.append(1)

    def tearDown(self):
        announce.clear()
        announce.bind(show=None, hide=None, ask=None, log=None)

    # ── the gate itself ──────────────────────────────────────────────────────
    def test_a_fresh_install_asks(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            self.assertEqual(announce.policy("checkin"), "ask")
            self.assertTrue(announce.gate_enabled())
            self.assertTrue(announce.gated("reminder"))

    def test_an_offer_is_not_the_content(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            out = announce.offer(source="checkin", title="Check-in",
                                 body="Want a break?", deliver=self.deliver)
        self.assertEqual(out, "offered")
        self.assertEqual(self.deliveries, [])          # nothing was said
        self.assertEqual(self.ui.shown, [("Check-in", "Want a break?")])
        self.assertEqual(len(self.ui.questions), 1)
        self.assertIn("do they want to hear it", self.ui.questions[0])
        self.assertTrue(announce.is_pending())

    def test_yes_delivers_exactly_once(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertTrue(announce.accept())
            self.assertFalse(announce.accept())         # second yes has nothing to answer
        self.assertEqual(len(self.deliveries), 1)
        self.assertIsNone(announce.pending())
        self.assertEqual(self.ui.hidden, 1)

    def test_no_says_nothing_and_is_forgotten(self):
        """The user chose 'ask again next time': a no leaves no memory."""
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertTrue(announce.reject())
            self.assertEqual(self.deliveries, [])
            # and the same source is still gated afterwards
            self.assertTrue(announce.gated("checkin"))

    def test_an_unanswered_offer_expires(self):
        """An offer nobody answers is dropped, and the banner goes with it."""
        clock = [1000.0]
        with mock.patch.object(cm, "load_api_keys", return_value={}), \
             mock.patch.object(announce, "_now", side_effect=lambda: clock[0]):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertTrue(announce.is_pending())
            clock[0] += announce.OFFER_TIMEOUT + 1
            self.assertFalse(announce.is_pending())
            self.assertTrue(announce.sweep())
        self.assertEqual(self.deliveries, [])
        self.assertEqual(self.ui.hidden, 1)

    def test_a_newer_offer_replaces_the_older_one(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="first", deliver=self.deliver)
            announce.offer(source="news_watch", title="second", deliver=self.deliver)
            self.assertEqual(announce.pending().title, "second")
            announce.accept()
        self.assertEqual(len(self.deliveries), 1)

    # ── policy ───────────────────────────────────────────────────────────────
    def test_always_delivers_at_once(self):
        with mock.patch.object(cm, "load_api_keys",
                               return_value={"announce_policy": {"news_watch": "always"}}):
            out = announce.offer(source="news_watch", title="News", deliver=self.deliver)
        self.assertEqual(out, "delivered")
        self.assertEqual(len(self.deliveries), 1)
        self.assertEqual(self.ui.shown, [])

    def test_never_suppresses_without_asking(self):
        with mock.patch.object(cm, "load_api_keys",
                               return_value={"announce_policy": {"checkin": "never"}}):
            out = announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
        self.assertEqual(out, "suppressed")
        self.assertEqual(self.deliveries, [])
        self.assertEqual(self.ui.shown, [])

    def test_the_whole_gate_can_be_switched_off(self):
        with mock.patch.object(cm, "load_api_keys",
                               return_value={"announce_gate_enabled": False}):
            self.assertFalse(announce.gate_enabled())
            out = announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
        self.assertEqual(out, "delivered")
        self.assertEqual(len(self.deliveries), 1)

    def test_an_unknown_policy_value_falls_back_to_asking(self):
        with mock.patch.object(cm, "load_api_keys",
                               return_value={"announce_policy": {"checkin": "sometimes"}}):
            self.assertEqual(announce.policy("checkin"), "ask")

    def test_set_policy_writes_through(self):
        with mock.patch.object(cm, "get_announce_policy", return_value={}), \
             mock.patch.object(cm, "save_announce_policy") as save:
            announce.set_policy("checkin", "always")
        save.assert_called_once_with({"checkin": "always"})
        with self.assertRaises(ValueError):
            announce.set_policy("checkin", "perhaps")

    # ── the spoken answer ───────────────────────────────────────────────────
    def test_a_bare_yes_is_the_answer(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertEqual(announce.answer("yes"), "yes")
        self.assertEqual(len(self.deliveries), 1)

    def test_a_bare_no_is_the_answer(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertEqual(announce.answer("not now"), "no")
        self.assertEqual(self.deliveries, [])

    def test_diacritics_and_case_do_not_matter(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertEqual(announce.answer("  BẸẸNI "), "yes")

    def test_anything_else_is_an_ordinary_turn(self):
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=self.deliver)
            self.assertIsNone(announce.answer("yes but later"))
            self.assertIsNone(announce.answer("what time is it"))
            self.assertEqual(len(self.deliveries), 0)
            self.assertTrue(announce.is_pending())

    def test_yes_is_not_an_answer_when_nothing_is_pending(self):
        self.assertIsNone(announce.answer("yes"))

    def test_yes_and_no_are_never_the_same_word(self):
        overlap = announce._YES & announce._NO
        self.assertEqual(set(overlap), set(), f"ambiguous answers: {overlap}")


class VoiceAnswerTests(unittest.TestCase):
    def setUp(self):
        announce.clear()
        announce.bind(show=lambda t, d: None, hide=lambda: None,
                      ask=lambda t: None, log=lambda m: None)
        self.deliveries = []

    def tearDown(self):
        announce.clear()
        announce.bind(show=None, hide=None, ask=None, log=None)

    def test_a_pending_offer_takes_the_yes_from_the_parser(self):
        from core.voice_commands import parse_voice_command
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in",
                           deliver=lambda: self.deliveries.append(1))
            command = parse_voice_command("Adesuwa, yes please")
        self.assertEqual(command.action, "announce_yes")
        self.assertEqual(len(self.deliveries), 1)

    def test_no_offer_means_yes_is_an_ordinary_turn(self):
        from core.voice_commands import parse_voice_command
        self.assertIsNone(parse_voice_command("yes"))

    def test_the_user_is_addressed_by_name_and_still_answered(self):
        from core.voice_commands import parse_voice_command
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            announce.offer(source="checkin", title="Check-in", deliver=lambda: None)
            self.assertEqual(parse_voice_command("adesuwa tell me").action, "announce_yes")


class GateControlTests(unittest.TestCase):
    """A gate you cannot switch off is the next complaint."""

    def tearDown(self):
        announce.clear()
        announce.bind(show=None, hide=None, ask=None, log=None)

    def test_the_gate_can_be_switched_off_by_voice(self):
        from core.voice_commands import parse_voice_command
        self.assertEqual(parse_voice_command("just tell me").action, "announce_off")
        self.assertEqual(parse_voice_command("stop asking me").action, "announce_off")

    def test_the_gate_can_be_switched_back_on_by_voice(self):
        from core.voice_commands import parse_voice_command
        self.assertEqual(parse_voice_command("ask before you speak").action, "announce_on")
        self.assertEqual(parse_voice_command("always ask first").action, "announce_on")

    def test_an_ordinary_sentence_is_not_a_gate_command(self):
        from core.voice_commands import parse_voice_command
        self.assertIsNone(parse_voice_command("tell me a joke"))
        self.assertIsNone(parse_voice_command("ask me about my day"))


class EngineGateTests(unittest.TestCase):
    """The routine engine offers when the host can, and says it when it cannot."""

    def setUp(self):
        announce.clear()
        announce.bind(show=lambda t, d: None, hide=lambda: None,
                      ask=lambda t: None, log=lambda m: None)

    def tearDown(self):
        announce.clear()
        announce.bind(show=None, hide=None, ask=None, log=None)

    def _engine(self, host):
        import tempfile
        from core.routines.engine import RoutineEngine
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return RoutineEngine(path=tmp.name + "/routines.json", host=host, autostart=False)

    def test_a_host_without_offer_says_it_at_once(self):
        said = []

        class Host:
            def say(self, text):
                said.append(text)

            def prompt(self, text):
                said.append(text)

        eng = self._engine(Host())
        routine = {"id": "r1", "name": "Remind me", "kind": "say", "text": "stretch",
                   "system": True, "builtin": "", "options": {}}
        self.assertEqual(eng._fire(routine), "ran")
        self.assertEqual(said, ["stretch"])

    def test_a_host_with_offer_gets_the_offer_not_the_content(self):
        said, offered = [], []

        class Host:
            def say(self, text):
                said.append(text)

            def offer(self, *, source, title, body, deliver):
                offered.append((source, title, body))
                return announce.offer(source=source, title=title, body=body,
                                      deliver=deliver)

        eng = self._engine(Host())
        routine = {"id": "r1", "name": "Remind me", "kind": "say", "text": "stretch",
                   "system": True, "builtin": "", "options": {}}
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            result = eng._fire(routine)
        self.assertEqual(result, "offered")
        self.assertEqual(said, [])                       # nothing spoken yet
        self.assertEqual(offered[0][0], "reminder")

    def test_run_now_is_not_asked_again(self):
        """A user pressing 'run now' already asked for it."""
        offered = []

        class Host:
            def say(self, text):
                pass

            def offer(self, *, source, title, body, deliver):
                offered.append(title)
                return "offered"

        eng = self._engine(Host())
        routine = {"id": "r1", "name": "Remind me", "kind": "say", "text": "stretch",
                   "system": True, "builtin": "", "options": {}}
        self.assertEqual(eng._fire(routine, manual=True), "ran")
        self.assertEqual(offered, [])

    def test_the_whole_loop_asks_then_answers(self):
        """A routine fires, nothing is said, a no costs nothing, a yes speaks."""
        import time as _t
        said, shown = [], []

        class Host:
            def ready(self):
                return True

            def idle_seconds(self):
                return 20.0

            def say(self, text):
                said.append(text)

            def offer(self, *, source, title, body, deliver):
                return announce.offer(source=source, title=title, body=body,
                                      deliver=deliver)

        eng = self._engine(Host())
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            eng.add(name="Stretch", kind="say", text="Time to stretch",
                    trigger={"type": "time", "rule": {"type": "interval", "minutes": 30}},
                    system=False)

            def due():
                eng._doc["routines"][0]["next_ts"] = _t.time() - 1
                eng._save()

            due()
            eng.tick()
            self.assertEqual(said, [])                 # asked, not told
            self.assertTrue(announce.is_pending())
            self.assertEqual(eng.list()[0]["last_result"], "offered")

            self.assertEqual(announce.answer("no"), "no")
            self.assertEqual(said, [])

            due()                                       # a no is not remembered
            eng.tick()
            self.assertTrue(announce.is_pending())
            self.assertEqual(announce.answer("yes"), "yes")
            self.assertEqual(said, ["Time to stretch"])

    def test_a_builtin_routine_is_offered_under_its_own_source(self):
        seen = []

        class Host:
            def builtin(self, name, options):
                seen.append(name)

            def offer(self, *, source, title, body, deliver):
                seen.append(("offer", source))
                return announce.offer(source=source, title=title, body=body,
                                      deliver=deliver)

        eng = self._engine(Host())
        routine = {"id": "r1", "name": "Check-in", "kind": "builtin", "text": "",
                   "system": True, "builtin": "checkin", "options": {}}
        with mock.patch.object(cm, "load_api_keys", return_value={}):
            eng._fire(routine)
        self.assertEqual(seen, [("offer", "checkin")])
        self.assertTrue(announce.is_pending())     # waiting, not delivered


if __name__ == "__main__":
    unittest.main()

"""The Live model ladder can be extended by the user.

The conversation model is not a free choice — a Live model has to accept audio
output and the realtime config — so the app does not guess at model names. It
does let the user name their own rungs, tried before the two known-good ones.
"""
from __future__ import annotations

import unittest
from unittest import mock

from core import gemini
from memory import config_manager


class LiveModelLadderTests(unittest.TestCase):
    def setUp(self):
        self._path = config_manager.CONFIG_FILE
        self.tmp = mock.patch.object(config_manager, "CONFIG_FILE", None)
        # Point the loader at a throwaway file so no real config is read.
        import pathlib
        import tempfile
        self._dir = tempfile.TemporaryDirectory()
        config_manager.CONFIG_FILE = pathlib.Path(self._dir.name) / "api_keys.json"

    def tearDown(self):
        self.tmp.stop()
        config_manager.CONFIG_FILE = self._path
        self._dir.cleanup()

    def test_with_no_user_models_the_built_in_ladder_is_used(self):
        self.assertEqual(gemini.live_models(), gemini.LIVE_MODELS)

    def test_a_user_model_is_tried_first(self):
        config_manager.save_live_models(["models/my-own-live-model"])
        ladder = gemini.live_models()
        self.assertEqual(ladder[0], "models/my-own-live-model")
        # The known-good rungs stay as the fallback.
        for builtin in gemini.LIVE_MODELS:
            self.assertIn(builtin, ladder)

    def test_duplicates_and_blanks_are_dropped(self):
        config_manager.save_live_models(
            ["models/a", "", "models/a", "   ", "models/b"])
        self.assertEqual(config_manager.get_live_models(),
                         ["models/a", "models/b"])

    def test_a_single_string_is_accepted(self):
        config_manager.update_config(live_models="models/one-model")
        self.assertEqual(config_manager.get_live_models(), ["models/one-model"])

    def test_a_non_list_value_is_ignored(self):
        config_manager.update_config(live_models=42)
        self.assertEqual(config_manager.get_live_models(), [])
        self.assertEqual(gemini.live_models(), gemini.LIVE_MODELS)

    def test_live_model_picks_the_first_non_cooling_rung(self):
        config_manager.save_live_models(["models/user-model"])
        self.assertEqual(gemini.live_model(), "models/user-model")

    def test_a_cooled_user_model_is_skipped_for_the_next_rung(self):
        config_manager.save_live_models(["models/user-model"])
        gemini._cool("models/user-model", 60)
        try:
            self.assertEqual(gemini.live_model(), gemini.LIVE_MODELS[0])
        finally:
            gemini._cooldown.pop("models/user-model", None)

    def test_a_config_that_cannot_be_read_falls_back_to_the_defaults(self):
        with mock.patch.object(config_manager, "load_api_keys",
                               side_effect=OSError("unreadable")):
            self.assertEqual(gemini.live_models(), gemini.LIVE_MODELS)


if __name__ == "__main__":
    unittest.main()


class ProvidersPanelWiringTests(unittest.TestCase):
    """The Qt panel cannot be instantiated here, so its wiring is read as text.

    Same approach as tests/test_mode_switches.py: a control that is added but
    never read back, or never saved, is the failure mode worth guarding.
    """

    def setUp(self):
        import pathlib
        self.source = (pathlib.Path(__file__).resolve().parent.parent
                       / "gui" / "providers_panel.py").read_text(encoding="utf-8")

    def test_the_panel_has_an_editable_live_model_box(self):
        self.assertIn("def _live_models_box", self.source)
        self.assertIn("LIVE MODELS", self.source)

    def test_the_box_is_shown_in_the_gemini_branch(self):
        self.assertIn("self._body_lay.addWidget(self._live_models_box())", self.source)

    def test_saving_the_panel_persists_the_live_models(self):
        self.assertIn("self._save_live_models()", self.source)

    def test_the_draft_survives_a_form_rebuild(self):
        self.assertIn("self._live_draft", self.source)
        self.assertIn("self._live_draft_changed", self.source)

    def test_changing_the_ladder_reconnects_the_engine(self):
        """Otherwise naming a new model would look like it was ignored."""
        self.assertIn("get_live_models()", self.source)
        fingerprint = self.source.split("def _engine_fingerprint")[1]
        self.assertIn("get_live_models()", fingerprint)

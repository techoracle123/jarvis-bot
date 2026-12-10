from __future__ import annotations

import importlib
import sys
import types
import unittest
from unittest.mock import patch

try:
    import numpy as np
except ImportError:  # Avatar geometry is an optional test dependency in stripped envs.
    np = None


def _avatar_class_with_qt_stubs():
    """Load the numerical avatar rig without requiring a native Qt display."""
    qt = types.ModuleType("PyQt6")
    core = types.ModuleType("PyQt6.QtCore")
    gui = types.ModuleType("PyQt6.QtGui")
    dummy = type("QtSymbolStub", (), {})
    for name in ("QLineF", "QPointF", "QRectF", "Qt"):
        setattr(core, name, dummy)
    for name in ("QBrush", "QColor", "QPainter", "QPen", "QPolygonF", "QRadialGradient"):
        setattr(gui, name, dummy)
    qt.QtCore, qt.QtGui = core, gui
    with patch.dict(sys.modules, {"PyQt6": qt, "PyQt6.QtCore": core, "PyQt6.QtGui": gui}):
        sys.modules.pop("core.avatar", None)
        module = importlib.import_module("core.avatar")
        return module.HoloAvatar


@unittest.skipIf(np is None, "numpy is required to test the avatar mesh")
class AvatarEmotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.HoloAvatar = _avatar_class_with_qt_stubs()

    def _pose_for(self, emotion: str):
        face = self.HoloAvatar()
        for _ in range(70):
            face.step(1 / 60, 0.0, state="LISTENING", emotion=emotion)
        verts, _ = face._pose()
        return face, verts

    def test_happy_expression_lifts_actual_mouth_corners(self):
        neutral, nv = self._pose_for("neutral")
        happy, hv = self._pose_for("happy")
        corners = happy._lm["lips_out"][[0, 10]]
        self.assertTrue(np.all(hv[corners, 1] > nv[corners, 1]))
        self.assertTrue(np.isfinite(hv).all())

    def test_sad_expression_drops_corners_and_lifts_inner_brows(self):
        neutral, nv = self._pose_for("neutral")
        sad, sv = self._pose_for("sad")
        corners = sad._lm["lips_out"][[0, 10]]
        inner = sad._lm["brow_l"][-1]
        self.assertTrue(np.all(sv[corners, 1] < nv[corners, 1]))
        self.assertGreater(sv[inner, 1], nv[inner, 1])

    def test_anxious_and_surprised_are_bounded_and_eye_opening_changes(self):
        neutral, _ = self._pose_for("neutral")
        anxious, av = self._pose_for("anxious")
        self.assertGreater(anxious._lids, neutral._lids)
        self.assertLessEqual(anxious._lids, 1.12)
        self.assertTrue(np.isfinite(av).all())
        surprised, _ = self._pose_for("surprised")
        self.assertEqual(surprised._mood, "surprised")
        self.assertGreater(surprised._mouth, neutral._mouth)

    def test_amused_expression_has_a_smile_and_expressive_jaw(self):
        face, vertices = self._pose_for("amused")
        self.assertEqual(face._mood, "amused")
        self.assertGreater(face._mouth, 0.0)
        self.assertTrue(np.isfinite(vertices).all())

    def test_unknown_emotion_safely_returns_to_neutral(self):
        face, _ = self._pose_for("not-a-mood")
        self.assertEqual(face._mood, "neutral")
        self.assertTrue(np.isfinite(face._v).all())

    def test_sleep_state_actually_closes_eyes(self):
        awake, _ = self._pose_for("neutral")
        sleeping = self.HoloAvatar()
        for _ in range(100):
            sleeping.step(1 / 60, 0.0, state="SLEEPING")
        self.assertLess(sleeping._lids, awake._lids)


if __name__ == "__main__":
    unittest.main()

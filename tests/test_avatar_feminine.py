import unittest

try:
    import numpy as np
except ImportError:
    np = None

from core.avatar_mesh import LANDMARKS, _feminine_shape


@unittest.skipIf(np is None, "numpy is required to test avatar geometry")
class FeminineAvatarTests(unittest.TestCase):
    def test_tapers_chin_and_softens_brow_without_moving_upper_face(self):
        verts = np.zeros((500, 3), dtype=np.float64)
        verts[:, 1] = np.linspace(1.0, -1.0, len(verts))
        verts[:, 0] = 0.5
        verts[LANDMARKS["lips_out"], 1] = -0.5
        brow_ids = LANDMARKS["brow_l"] + LANDMARKS["brow_r"]
        verts[brow_ids, 1] = 0.25
        verts[brow_ids, 2] = 0.4
        upper_x = verts[0, 0]
        chin_x = verts[-1, 0]

        shaped = _feminine_shape(verts, len(verts))

        self.assertEqual(shaped[0, 0], upper_x)
        self.assertLess(abs(shaped[-1, 0]), abs(chin_x))
        self.assertTrue(np.all(shaped[brow_ids, 2] < verts[brow_ids, 2]))
        self.assertTrue(np.isfinite(shaped).all())
        self.assertTrue(np.array_equal(verts[:, 0], np.full(len(verts), 0.5)))


if __name__ == "__main__":
    unittest.main()

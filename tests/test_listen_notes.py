import unittest

from jarvis_bot.core.listen_notes import ListenNotes


class ListenNotesTests(unittest.TestCase):
    def test_add_and_recap(self):
        n = ListenNotes(max_items=50)
        n.add("hello class")
        n.add("what is OSR")
        recap = n.recap()
        self.assertIn("hello class", recap)
        self.assertIn("OSR", recap)

    def test_recap_is_bounded(self):
        n = ListenNotes(max_items=100)
        for i in range(20):
            n.add(f"line {i}")
        recap = n.recap(max_items=3)
        self.assertEqual(len(recap.strip().splitlines()), 3)
        self.assertNotIn("line 0", recap)
        self.assertIn("line 19", recap)

    def test_clear(self):
        n = ListenNotes()
        n.add("something")
        self.assertEqual(n.clear(), 1)
        self.assertTrue(n.is_empty())
        self.assertIn("not heard anything", n.recap())

    def test_bounded_items(self):
        n = ListenNotes(max_items=3)
        for i in range(10):
            n.add(f"x{i}")
        self.assertEqual(len(n), 3)

    def test_no_persistence_api(self):
        self.assertFalse(hasattr(ListenNotes, "save"))
        self.assertFalse(hasattr(ListenNotes, "load"))
        self.assertFalse(hasattr(ListenNotes, "persist"))

    def test_partial_marked(self):
        n = ListenNotes()
        n.add_partial("partial text")
        self.assertIn("…", n.recap())

    def test_empty_rejected(self):
        n = ListenNotes()
        with self.assertRaises(ValueError):
            n.add("   ")

    def test_snapshot_is_plain_data(self):
        n = ListenNotes()
        n.add("hi")
        data = n.to_list()
        self.assertIsInstance(data, list)
        self.assertEqual(data[0]["text"], "hi")


if __name__ == "__main__":
    unittest.main()

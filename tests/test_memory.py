import tempfile
import unittest
from pathlib import Path

from jarvis_bot.core.memory import Category, MemoryRejected, MemoryStore


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.path = Path(self._d.name) / "memories.json"
        self.store = MemoryStore(self.path)

    def tearDown(self):
        self._d.cleanup()

    def test_add_and_list(self):
        self.store.add(Category.PERSONAL, "likes tea")
        self.store.add("fact", "OSR means open source robotics")
        self.assertEqual(len(self.store), 2)
        self.assertEqual(len(self.store.list("personal")), 1)

    def test_delete(self):
        item = self.store.add("fact", "temporary")
        self.assertTrue(self.store.delete(item.id))
        self.assertIsNone(self.store.get(item.id))
        self.assertFalse(self.store.delete(item.id))

    def test_delete_where(self):
        self.store.add("fact", "alpha")
        self.store.add("fact", "beta")
        self.store.add("personal", "gamma")
        n = self.store.delete_where(category="fact")
        self.assertEqual(n, 2)
        self.assertEqual(len(self.store), 1)

    def test_search(self):
        self.store.add("fact", "the capital of Nigeria is Abuja")
        self.assertEqual(len(self.store.search("abuja")), 1)
        self.assertEqual(len(self.store.search("lagos")), 0)

    def test_categories_summary(self):
        self.store.add("fact", "one")
        self.store.add("preference", "two")
        summary = self.store.categories()
        self.assertEqual(summary["fact"], 1)
        self.assertEqual(summary["preference"], 1)

    def test_secret_rejected(self):
        with self.assertRaises(MemoryRejected):
            self.store.add("personal", "my password is hunter2")
        with self.assertRaises(MemoryRejected):
            self.store.add("personal", "api_key: abcdef123456")

    def test_secret_override(self):
        item = self.store.add("personal", "token: abc", allow_secret=True)
        self.assertEqual(item.text, "token: abc")

    def test_persistence_roundtrip(self):
        self.store.add("fact", "remember me")
        self.store.save()
        loaded = MemoryStore(self.path)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded.list()[0].text, "remember me")

    def test_invalid_category(self):
        with self.assertRaises(ValueError):
            self.store.add("nonsense", "text")

    def test_empty_rejected(self):
        with self.assertRaises(ValueError):
            self.store.add("fact", "   ")

    def test_bounded(self):
        store = MemoryStore(self.path, max_items=5)
        for i in range(10):
            store.add("fact", f"item {i}")
        self.assertEqual(len(store), 5)
        self.assertEqual(store.list()[0].text, "item 9")

    def test_clear(self):
        self.store.add("fact", "a")
        self.assertEqual(self.store.clear(), 1)
        self.assertEqual(len(self.store), 0)


if __name__ == "__main__":
    unittest.main()

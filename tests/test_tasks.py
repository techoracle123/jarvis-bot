import unittest

from jarvis_bot.core.tasks import TaskManager


class TaskManagerTests(unittest.TestCase):
    def test_lifecycle(self):
        m = TaskManager()
        t = m.add_task("write tests")
        self.assertEqual(t.status, "pending")
        m.start(t.id)
        self.assertEqual(m.tasks("in_progress")[0].id, t.id)
        m.complete(t.id, "all green")
        self.assertEqual(m.tasks("done")[0].result, "all green")

    def test_cancel(self):
        m = TaskManager()
        t = m.add_task("risky")
        m.cancel(t.id, "user changed mind")
        self.assertEqual(m.tasks("cancelled")[0].id, t.id)

    def test_unknown_task(self):
        m = TaskManager()
        self.assertIsNone(m.start("nope"))
        self.assertIsNone(m.complete("nope"))

    def test_history_records_actions(self):
        m = TaskManager()
        t = m.add_task("x")
        m.start(t.id)
        m.complete(t.id)
        actions = [e.action for e in m.history()]
        self.assertIn("task_created", actions)
        self.assertIn("task_completed", actions)

    def test_history_bounded(self):
        m = TaskManager(max_history=5)
        for i in range(10):
            m.log("x", str(i))
        self.assertEqual(len(m.history()), 5)
        self.assertEqual(m.history()[-1].detail, "9")

    def test_stats(self):
        m = TaskManager()
        t = m.add_task("a")
        m.start(t.id)
        stats = m.stats()
        self.assertEqual(stats["in_progress"], 1)

    def test_clear_finished(self):
        m = TaskManager()
        t = m.add_task("a")
        m.complete(t.id)
        self.assertEqual(m.clear_finished(), 1)
        self.assertEqual(len(m.tasks()), 0)

    def test_history_snapshot_plain(self):
        m = TaskManager()
        m.log("test", "detail", "ok")
        snap = m.history_snapshot()
        self.assertEqual(snap[0]["status"], "ok")


if __name__ == "__main__":
    unittest.main()

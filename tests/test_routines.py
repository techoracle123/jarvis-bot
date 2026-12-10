import unittest

from jarvis_bot.core.routines import (
    FocusTimer,
    ReminderStore,
    Routine,
    RoutineLibrary,
    RoutineRunner,
    parse_duration_minutes,
)


class FakeClock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class RoutineTests(unittest.TestCase):
    def test_library_defaults(self):
        lib = RoutineLibrary.with_defaults()
        self.assertIn("morning", lib.names())
        self.assertIsNotNone(lib.get("morning"))
        self.assertIsNone(lib.get("nonexistent"))

    def test_runner_starts_first_step(self):
        clock = FakeClock()
        events = []
        lib = RoutineLibrary()
        r = Routine("demo")
        r.add_step("one", "do one", 1.0)
        r.add_step("two", "do two", 1.0)
        lib.register(r)
        runner = RoutineRunner(lib, clock=clock, on_event=events.append)
        runner.start("demo")
        self.assertEqual(runner.current_step.name, "one")
        self.assertTrue(any(e.kind == "started" for e in events))
        self.assertTrue(any(e.kind == "step_started" and e.step_name == "one" for e in events))

    def test_runner_advances_with_time(self):
        clock = FakeClock()
        lib = RoutineLibrary()
        r = Routine("demo")
        r.add_step("one", duration_s=2.0)
        r.add_step("two", duration_s=2.0)
        lib.register(r)
        runner = RoutineRunner(lib, clock=clock)
        runner.start("demo")
        clock.advance(1.0)
        self.assertEqual(runner.current_step.name, "one")
        clock.advance(1.5)
        events = runner.tick()
        self.assertTrue(any(e.kind == "step_completed" for e in events))
        self.assertEqual(runner.current_step.name, "two")

    def test_runner_completes(self):
        clock = FakeClock()
        lib = RoutineLibrary()
        r = Routine("demo")
        r.add_step("one", duration_s=1.0)
        lib.register(r)
        events = []
        runner = RoutineRunner(lib, clock=clock, on_event=events.append)
        runner.start("demo")
        clock.advance(1.5)
        runner.tick()
        self.assertIsNone(runner.active)
        self.assertIn("demo", runner.finished)
        self.assertTrue(any(e.kind == "completed" for e in events))

    def test_cancel(self):
        clock = FakeClock()
        lib = RoutineLibrary()
        r = Routine("demo")
        r.add_step("one", duration_s=10.0)
        lib.register(r)
        runner = RoutineRunner(lib, clock=clock)
        runner.start("demo")
        ev = runner.cancel("user")
        self.assertIsNotNone(ev)
        self.assertIsNone(runner.active)
        self.assertEqual(runner.cancel(), None)

    def test_unknown_routine(self):
        runner = RoutineRunner(clock=FakeClock())
        with self.assertRaises(KeyError):
            runner.start("ghost")


class ReminderTests(unittest.TestCase):
    def test_due(self):
        clock = FakeClock(100.0)
        store = ReminderStore(clock=clock)
        store.add("call bank", 60)
        self.assertEqual(len(store.due(now=130.0)), 0)
        due = store.due(now=200.0)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0].text, "call bank")
        self.assertEqual(len(store.due(now=300.0)), 0)

    def test_cancel(self):
        clock = FakeClock()
        store = ReminderStore(clock=clock)
        r = store.add("x", 1)
        self.assertTrue(store.cancel(r.id))
        self.assertEqual(len(store.pending()), 0)

    def test_clear_fired(self):
        clock = FakeClock()
        store = ReminderStore(clock=clock)
        store.add("x", 0)
        store.due(now=1.0)
        self.assertEqual(store.clear_fired(), 1)


class FocusTests(unittest.TestCase):
    def test_focus_window(self):
        clock = FakeClock(0.0)
        timer = FocusTimer(clock=clock)
        timer.start(25)
        self.assertTrue(timer.is_active())
        clock.advance(24 * 60)
        self.assertTrue(timer.is_active())
        clock.advance(2 * 60)
        self.assertFalse(timer.is_active())

    def test_stop(self):
        clock = FakeClock()
        timer = FocusTimer(clock=clock)
        timer.start(25)
        timer.stop()
        self.assertFalse(timer.is_active())

    def test_parse_duration(self):
        self.assertEqual(parse_duration_minutes("focus for 40 minutes"), 40.0)
        self.assertEqual(parse_duration_minutes("start focus", default=25.0), 25.0)


if __name__ == "__main__":
    unittest.main()

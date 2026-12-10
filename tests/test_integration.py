"""End-to-end logic tests across the vertical slices (no Qt widgets)."""

import tempfile
import unittest
from pathlib import Path

from jarvis_bot.config import Settings
from jarvis_bot.core.audio_output import InterruptionPolicy, OutputQueue
from jarvis_bot.core.listen_notes import ListenNotes
from jarvis_bot.core.memory import MemoryStore
from jarvis_bot.core.project_builder import ProjectBuilder
from jarvis_bot.core.session import Mode, Session
from jarvis_bot.core.tasks import TaskManager
from jarvis_bot.core.teaching import TeachingEngine
from jarvis_bot.core.trading import (
    BacktestEngine,
    CostModel,
    MovingAverageCross,
    PaperJournal,
    SyntheticBarSource,
)
from jarvis_bot.core.voice_commands import CommandType, parse_command


class FakeClock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class IntegrationTests(unittest.TestCase):
    def test_listen_only_flow(self):
        session = Session()
        notes = ListenNotes()
        # "listen only" -> silent, tools blocked.
        cmd = parse_command("listen only")
        self.assertEqual(cmd.type, CommandType.ENTER_LISTEN_ONLY)
        session.transition(Mode.LISTEN_ONLY, reason="voice")
        self.assertFalse(session.speak_allowed())
        self.assertFalse(session.tools_allowed())
        # Classroom speech is captured in RAM only.
        notes.add("the lecture on operating systems")
        self.assertIn("operating systems", notes.recap())
        # Recap is bounded and clearable.
        self.assertEqual(parse_command("what did you hear").type, CommandType.RECAP)
        self.assertGreater(len(notes.recap(max_items=1)), 0)
        self.assertEqual(parse_command("clear notes").type, CommandType.CLEAR_NOTES)
        notes.clear()
        self.assertTrue(notes.is_empty())
        self.assertFalse(hasattr(notes, "save"))

    def test_teaching_flow_returns_to_quiet_listening(self):
        session = Session()
        teaching = TeachingEngine()
        session.transition(Mode.TEACHING, reason="voice")
        teaching.start(return_mode=Mode.LISTEN_ONLY)
        answer = teaching.answer("what does OSR mean?")
        self.assertTrue(answer.known)
        self.assertEqual(answer.matched_term, "OSR")
        self.assertTrue(session.speak_allowed(), "teaching answers are audible")
        self.assertTrue(answer.return_to_listen_only)
        self.assertEqual(teaching.finish_answer(), Mode.LISTEN_ONLY)
        teaching.stop()
        session.transition(Mode.LISTEN_ONLY, reason="answered")
        self.assertFalse(session.speak_allowed())

    def test_trading_flow_is_read_only(self):
        session = Session()
        session.transition(Mode.TRADING, reason="voice")
        self.assertEqual(session.state.mode, Mode.TRADING)
        bars = SyntheticBarSource(n=200, seed=3).load()
        result = BacktestEngine(costs=CostModel()).run(bars, MovingAverageCross(5, 20), "TEST")
        self.assertGreater(result.metrics.total_costs, 0.0)
        self.assertIn("not investment advice", result.format_report())
        journal = PaperJournal(costs=CostModel())
        trade = journal.open("TEST", "long", 1.0, 100.0, "voice")
        self.assertEqual(trade.status, "open")
        with self.assertRaises(Exception):
            journal.place_order("TEST", "buy", 1.0, 100.0)

    def test_project_builder_flow(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "main.py").write_text("X = 1\n")
            builder = ProjectBuilder()
            inspection = builder.select_workspace(root)
            self.assertTrue(inspection.valid)
            steps = builder.plan("edit main.py")
            self.assertTrue(steps)
            edit_index = next(i for i, s in enumerate(steps) if s.kind == "edit")
            steps[edit_index].edit.old_text = "X = 1"
            steps[edit_index].edit.new_text = "X = 2"
            builder.approve_step(edit_index)
            builder.execute_step(edit_index)
            self.assertEqual((root / "main.py").read_text(), "X = 2\n")
            self.assertEqual(builder.rollback(), 1)
            self.assertEqual((root / "main.py").read_text(), "X = 1\n")
            builder.cleanup()

    def test_memory_and_task_controls(self):
        with tempfile.TemporaryDirectory() as d:
            store = MemoryStore(Path(d) / "memories.json")
            item = store.add("preference", "dark theme")
            store.save()
            self.assertEqual(len(store.search("dark")), 1)
            self.assertTrue(store.delete(item.id))
            store.save()
            self.assertEqual(len(MemoryStore(Path(d) / "memories.json")), 0)

        tasks = TaskManager()
        task = tasks.add_task("ship it")
        tasks.start(task.id)
        tasks.complete(task.id, "done")
        self.assertEqual(tasks.tasks("done")[0].id, task.id)
        self.assertEqual(len(tasks.history()), 3)

    def test_interruption_priority_flow(self):
        q = OutputQueue(policy=InterruptionPolicy.from_sensitivity("fast"))
        q.enqueue(b"stale", "mic", timestamp=1.0)
        q.enqueue(b"reply", "tts", timestamp=1.5)
        result = q.prioritize(speech_started_at=2.0, now=2.0)
        self.assertEqual(result.dropped_mic, 1)
        self.assertEqual([c.kind for c in result.kept], ["tts"])
        self.assertEqual(q.interrupt(now=2.0), 1)

    def test_settings_defaults_are_safe(self):
        s = Settings()
        self.assertFalse(s.news_enabled)
        self.assertEqual(s.interruption_sensitivity, "fast")
        self.assertFalse(s.remember_classroom_speech)


if __name__ == "__main__":
    unittest.main()

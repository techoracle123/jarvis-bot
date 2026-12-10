import tempfile
import unittest
from pathlib import Path

from jarvis_bot.core.project_builder import (
    Edit,
    ProjectBuilder,
    VerifyResult,
    inspect_workspace,
)
from jarvis_bot.core.safety import ActionPolicy, RiskLevel


class FakeRunner:
    def __init__(self, results=None):
        self.calls = []
        self.results = results or {}

    def __call__(self, command, cwd, timeout_s):
        from jarvis_bot.core.project_builder import CommandResult

        self.calls.append((command, str(cwd), timeout_s))
        rc, out = self.results.get(command, (0, "ok"))
        return CommandResult(command, rc, out, "")


class WorkspaceTests(unittest.TestCase):
    def test_inspect_python(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "main.py").write_text("print('hi')\n")
            (p / "tests").mkdir()
            insp = inspect_workspace(p)
            self.assertTrue(insp.valid)
            self.assertEqual(insp.project_type, "python")
            self.assertIn("tests", insp.test_dirs)

    def test_inspect_missing(self):
        insp = inspect_workspace("/definitely/not/here")
        self.assertFalse(insp.valid)

    def test_inspect_file_not_dir(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "file.txt"
            f.write_text("x")
            insp = inspect_workspace(f)
            self.assertFalse(insp.valid)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.root = Path(self._d.name)
        (self.root / "main.py").write_text("VALUE = 1\n")
        (self.root / "test_main.py").write_text("def test_x():\n    assert True\n")
        self.builder = ProjectBuilder(runner=FakeRunner())

    def tearDown(self):
        self.builder.cleanup()
        self._d.cleanup()

    def test_select_and_plan(self):
        self.builder.select_workspace(self.root)
        steps = self.builder.plan("add a feature to main.py")
        self.assertLessEqual(len(steps), self.builder.max_steps)
        kinds = [s.kind for s in steps]
        self.assertIn("inspect", kinds)
        self.assertIn("edit", kinds)
        self.assertIn("test", kinds)
        self.assertIn("verify", kinds)

    def test_select_invalid(self):
        with self.assertRaises(ValueError):
            self.builder.select_workspace("/definitely/not/here")

    def test_plan_requires_workspace(self):
        with self.assertRaises(RuntimeError):
            ProjectBuilder().plan("do things")

    def test_preview_edit(self):
        self.builder.select_workspace(self.root)
        self.builder.plan("edit main.py")
        idx = next(i for i, s in enumerate(self.builder.steps) if s.kind == "edit")
        preview = self.builder.preview_step(idx)
        self.assertIn("main.py", preview)

    def test_edit_requires_approval(self):
        self.builder.select_workspace(self.root)
        steps = self.builder.plan("edit main.py")
        idx = next(i for i, s in enumerate(steps) if s.kind == "edit")
        step = steps[idx]
        step.edit.old_text = "VALUE = 1"
        step.edit.new_text = "VALUE = 2"
        result = self.builder.execute_step(idx)
        self.assertEqual(result.status, "needs_approval")
        self.builder.approve_step(idx)
        result = self.builder.execute_step(idx)
        self.assertEqual(result.status, "done")
        self.assertEqual((self.root / "main.py").read_text(), "VALUE = 2\n")

    def test_rollback_restores(self):
        self.builder.select_workspace(self.root)
        steps = self.builder.plan("edit main.py")
        idx = next(i for i, s in enumerate(steps) if s.kind == "edit")
        steps[idx].edit.old_text = "VALUE = 1"
        steps[idx].edit.new_text = "VALUE = 2"
        self.builder.approve_step(idx)
        self.builder.execute_step(idx)
        restored = self.builder.rollback()
        self.assertEqual(restored, 1)
        self.assertEqual((self.root / "main.py").read_text(), "VALUE = 1\n")

    def test_edit_path_escape_rejected(self):
        edit = Edit("../outside.py", "a", "b")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                edit.apply(Path(d), Path(d) / "backups")

    def test_consequential_command_needs_approval(self):
        policy = ActionPolicy()
        d = policy.check("rm -rf build")
        self.assertEqual(d.level, RiskLevel.DESTRUCTIVE)
        self.assertTrue(d.needs_approval)

    def test_test_step_runs(self):
        runner = FakeRunner({"python3 -m pytest -q": (0, "1 passed")})
        builder = ProjectBuilder(runner=runner)
        builder.select_workspace(self.root)
        builder.plan("run tests")
        idx = next(i for i, s in enumerate(builder.steps) if s.kind == "test")
        result = builder.execute_step(idx)
        self.assertEqual(result.status, "done")
        self.assertIn("1 passed", result.result)

    def test_test_step_failure(self):
        runner = FakeRunner({"python3 -m pytest -q": (1, "boom")})
        builder = ProjectBuilder(runner=runner)
        builder.select_workspace(self.root)
        builder.plan("run tests")
        idx = next(i for i, s in enumerate(builder.steps) if s.kind == "test")
        result = builder.execute_step(idx)
        self.assertEqual(result.status, "failed")
        self.assertIn("boom", result.result)

    def test_cancel(self):
        self.builder.select_workspace(self.root)
        self.builder.plan("inspect")
        self.builder.cancel()
        result = self.builder.execute_step(0)
        self.assertEqual(result.status, "cancelled")

    def test_verify_result(self):
        builder = ProjectBuilder(runner=FakeRunner())
        builder.select_workspace(self.root)
        result = builder.verify()
        self.assertIsInstance(result, VerifyResult)
        names = [c[0] for c in result.checks]
        self.assertIn("compileall", names)

    def test_verify_fails_when_tests_fail(self):
        builder = ProjectBuilder(runner=FakeRunner({"python3 -m pytest -q": (1, "fail")}))
        builder.select_workspace(self.root)
        result = builder.verify()
        self.assertFalse(result.passed)


class EditTests(unittest.TestCase):
    def test_preview(self):
        e = Edit("a.py", "old", "new")
        preview = e.preview()
        self.assertIn("- old", preview)
        self.assertIn("+ new", preview)

    def test_no_change_rejected(self):
        with self.assertRaises(ValueError):
            Edit("a.py", "same", "same").validate()


if __name__ == "__main__":
    unittest.main()

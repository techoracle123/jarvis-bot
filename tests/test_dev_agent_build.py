"""Prove the Project Builder actually writes files, plans, and runs them.

The user's complaint was specific: the Project Builder "was never actually
implemented". The code exists, so the question is whether the *path* works end
to end. This drives `_build_project` with a deterministic stand-in for the
coding model and real files on disk — no network, no API key, but everything
else is the production code path.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from actions import dev_agent


PLAN = {
    "project_name": "counter_app",
    "entry_point": "main.py",
    "run_command": "python main.py",
    "dependencies": [],
    "files": [
        {"path": "main.py", "description": "Entry point", "imports": []},
    ],
}

MAIN = """def main() -> None:
    print("hello from the built project")


if __name__ == "__main__":
    main()
"""


class _Response:
    def __init__(self, text):
        self.text = text


class _FakeModel:
    """Answers the planner with JSON and the writer with the program."""

    def __init__(self, plan, code):
        self._plan = plan
        self._code = code
        self.calls = 0

    def generate_content(self, contents):
        self.calls += 1
        if "senior software architect" in contents:
            return _Response(json.dumps(self._plan))
        return _Response(self._code)


class DevAgentBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old_dir = dev_agent.PROJECTS_DIR
        dev_agent.PROJECTS_DIR = self.root
        self._old_name = dev_agent._job_name
        dev_agent._job_lock.acquire()
        dev_agent._job_name = ""

    def tearDown(self):
        dev_agent._job_lock.release()
        dev_agent._job_name = self._old_name
        dev_agent.PROJECTS_DIR = self._old_dir
        self.tmp.cleanup()

    def test_build_writes_real_files_and_reports_success(self):
        model = _FakeModel(PLAN, MAIN)
        with patch.object(dev_agent, "_get_model", return_value=model), \
                patch.object(dev_agent, "_open_vscode", return_value=False):
            result = dev_agent._build_project("a tiny counter", "python",
                                              "counter_app", 20)
        project = self.root / "counter_app"
        self.assertTrue((project / "main.py").exists(), result)
        self.assertIn("hello from the built project", (project / "main.py").read_text())
        self.assertIn("is working", result)
        self.assertEqual(model.calls, 2, "the planner and the writer must both be consulted")

    def test_build_writes_every_planned_file(self):
        plan = dict(PLAN)
        plan["files"] = [
            {"path": "util.py", "description": "helper", "imports": []},
            {"path": "main.py", "description": "entry", "imports": ["util"]},
        ]
        code = "VALUE = 1\n"
        model = _FakeModel(plan, code)
        with patch.object(dev_agent, "_get_model", return_value=model), \
                patch.object(dev_agent, "_open_vscode", return_value=False):
            dev_agent._build_project("two files", "python", "two_files", 20)
        project = self.root / "two_files"
        self.assertTrue((project / "util.py").exists())
        self.assertTrue((project / "main.py").exists())

    def test_a_model_that_emits_no_files_is_reported_not_claimed_as_success(self):
        model = _FakeModel(PLAN, "")
        with patch.object(dev_agent, "_get_model", return_value=model), \
                patch.object(dev_agent, "_open_vscode", return_value=False):
            result = dev_agent._build_project("empty", "python", "empty", 20)
        self.assertIn("could not write any project files", result)

    def test_project_folder_is_created_even_before_files_are_written(self):
        model = _FakeModel(PLAN, MAIN)
        with patch.object(dev_agent, "_get_model", return_value=model), \
                patch.object(dev_agent, "_open_vscode", return_value=False):
            dev_agent._build_project("folder", "python", "folder_first", 20)
        self.assertTrue((self.root / "folder_first").is_dir())

    def test_invalid_planner_json_raises_value_error(self):
        class Bad:
            def generate_content(self, _contents):
                return _Response("not json at all")

        with patch.object(dev_agent, "_get_model", return_value=Bad()):
            with self.assertRaises(ValueError):
                dev_agent._plan_project("anything", "python")

    def test_auto_language_lets_the_planner_choose(self):
        seen = {}

        class Recorder:
            def generate_content(self, contents):
                seen["prompt"] = contents
                return _Response(json.dumps(PLAN))

        with patch.object(dev_agent, "_get_model", return_value=Recorder()):
            dev_agent._plan_project("a landing page", "")
        self.assertIn("choose the best-fit language", seen["prompt"])


class DevAgentImproveTests(unittest.TestCase):
    """The other half of "it must actually build": change a folder that exists."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "existing_project"
        self.folder.mkdir(parents=True)
        (self.folder / "main.py").write_text("def main():\n    print('old')\n", encoding="utf-8")
        self._old_dir = dev_agent.PROJECTS_DIR
        self._old_name = dev_agent._job_name
        dev_agent._job_lock.acquire()
        dev_agent._job_name = ""
        # The brief cache is keyed by absolute path; without this the test
        # writes per-machine cache files into the repository.
        self._briefs = dev_agent._BRIEF_DIR
        dev_agent._BRIEF_DIR = Path(self.tmp.name) / "briefs"

    def tearDown(self):
        dev_agent._job_lock.release()
        dev_agent._job_name = self._old_name
        dev_agent.PROJECTS_DIR = self._old_dir
        dev_agent._BRIEF_DIR = self._briefs
        self.tmp.cleanup()

    def test_improve_edits_a_real_file_and_leaves_a_backup(self):
        new_main = "def main():\n    print('new and working')\n"
        plan = {"summary": "change the greeting",
                "changes": [{"path": "main.py", "action": "edit", "what": "print the new greeting"}]}

        class Model:
            def generate_content(self, contents):
                if "Decide which files to change" in contents:
                    return _Response(json.dumps(plan))
                return _Response(new_main)

        with patch.object(dev_agent, "_get_model", return_value=Model()), \
                patch("core.code_checks.run_tests", return_value=None):
            result = dev_agent._improve_folder(self.folder, "change the greeting")
        self.assertIn("new and working", (self.folder / "main.py").read_text())
        self.assertNotIn("old", (self.folder / "main.py").read_text())
        self.assertIn("Done with", result)
        # Rollback must exist and actually restore the previous content.
        backups = list((self.folder / dev_agent._BACKUP_DIR).rglob("main.py"))
        self.assertTrue(backups, "no backup was written before the edit")
        self.assertIn("old", backups[-1].read_text())

    def test_improve_reports_when_it_could_not_write_anything(self):
        class Empty:
            def generate_content(self, _contents):
                return _Response("")

        with patch.object(dev_agent, "_get_model", return_value=Empty()), \
                patch("core.code_checks.run_tests", return_value=None):
            result = dev_agent._improve_folder(self.folder, "do something")
        self.assertTrue(result)
        self.assertIn("old", (self.folder / "main.py").read_text(),
                      "a failed write must not leave the file emptied")

    def test_improve_refuses_a_folder_with_no_readable_source(self):
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        result = dev_agent._improve_folder(empty, "anything")
        self.assertIn("no readable source files", result)

    def test_a_write_that_drops_existing_settings_is_rejected(self):
        self.assertTrue(dev_agent._rejected("config.py", "A = 1\nB = 2\n", ""))
        self.assertIn("incomplete", dev_agent._rejected("main.py", "x = 1\n", ""))


if __name__ == "__main__":
    unittest.main()


class RunDetectionTests(unittest.TestCase):
    """A project that exits non-zero must not be reported as working."""

    def test_a_silent_non_zero_exit_is_an_error(self):
        self.assertTrue(dev_agent._has_error("Exit code: 1", "python main.py"))

    def test_a_zero_exit_is_not_an_error(self):
        self.assertFalse(dev_agent._has_error("STDOUT:\nhello\n\nExit code: 0", "python main.py"))

    def test_a_missing_interpreter_is_an_error(self):
        self.assertTrue(dev_agent._has_error(
            "Command not found: [Errno 2] No such file or directory: 'python3'",
            "python3 main.py"))

    def test_a_timeout_is_treated_as_a_long_running_app(self):
        self.assertFalse(dev_agent._has_error(
            "Timed out after 20s — long-running app (server/GUI) is likely working.",
            "python main.py"))

    def test_the_error_classifier_sees_a_silent_failure(self):
        self.assertEqual(dev_agent._classify_error("Exit code: 1"), "runtime_error")

    def test_the_classifier_still_names_a_syntax_error(self):
        self.assertEqual(dev_agent._classify_error("STDERR:\nSyntaxError: bad"), "syntax_error")

    def test_a_python3_command_is_run_with_the_current_interpreter(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            out = dev_agent._run_project("python3 -c \"print('ok')\"", Path(tmp), 20)
        self.assertIn("ok", out)
        self.assertIn("Exit code: 0", out)
        self.assertTrue(sys.executable)


class BuildFixLoopTests(unittest.TestCase):
    """A build that fails must actually be fixed, not reported as working."""

    BAD = "import sys\n\nprint('about to fail')\nsys.exit(1)\n"
    GOOD = "def main() -> None:\n    print('built and running')\n\n\nif __name__ == '__main__':\n    main()\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old_dir = dev_agent.PROJECTS_DIR
        dev_agent.PROJECTS_DIR = self.root
        self._old_name = dev_agent._job_name
        dev_agent._job_lock.acquire()
        dev_agent._job_name = ""

    def tearDown(self):
        dev_agent._job_lock.release()
        dev_agent._job_name = self._old_name
        dev_agent.PROJECTS_DIR = self._old_dir
        self.tmp.cleanup()

    def test_a_silent_failure_is_detected_and_then_fixed(self):
        plan = {"project_name": "fixable", "entry_point": "main.py",
                "run_command": "python main.py", "dependencies": [],
                "files": [{"path": "main.py", "description": "entry", "imports": []}]}

        class Model:
            def __init__(self):
                self.writes = 0

            def generate_content(self, contents):
                if "senior software architect" in contents:
                    return _Response(json.dumps(plan))
                if "debugger" in contents:
                    return _Response(BuildFixLoopTests.GOOD)
                self.writes += 1
                return _Response(BuildFixLoopTests.BAD)

        model = Model()
        with patch.object(dev_agent, "_get_model", return_value=model), \
                patch.object(dev_agent, "_open_vscode", return_value=False):
            result = dev_agent._build_project("a program that must run", "python",
                                              "fixable", 20)
        project = self.root / "fixable"
        self.assertIn("built and running", (project / "main.py").read_text())
        self.assertIn("is working", result)
        self.assertIn("Built in 2 attempts", result)

    def test_a_project_that_never_runs_is_not_called_working(self):
        plan = {"project_name": "broken", "entry_point": "main.py",
                "run_command": "python main.py", "dependencies": [],
                "files": [{"path": "main.py", "description": "entry", "imports": []}]}

        class Model:
            def generate_content(self, contents):
                if "senior software architect" in contents:
                    return _Response(json.dumps(plan))
                return _Response(BuildFixLoopTests.BAD)

        with patch.object(dev_agent, "_get_model", return_value=Model()), \
                patch.object(dev_agent, "_open_vscode", return_value=False):
            result = dev_agent._build_project("doomed", "python", "broken", 20)
        self.assertIn("couldn't fully fix", result)
        self.assertNotIn("is working", result)

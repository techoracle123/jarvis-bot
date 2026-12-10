"""Bounded project-builder workflow.

Pipeline: select workspace -> inspect -> plan -> preview edits -> approval for
consequential commands -> execute with progress/cancel -> run tests -> verify ->
rollback.

The builder never runs a command the :class:`ActionPolicy` has not approved,
and every file edit is backed up before it is applied so ``rollback`` can
restore the original bytes. Commands run with a timeout and bounded output.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Protocol, Sequence

from .safety import ActionPolicy, RiskLevel


@dataclass
class CommandResult:
    command: str
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


class CommandRunner(Protocol):
    def __call__(self, command: str, cwd: Path, timeout_s: float) -> CommandResult: ...


class SubprocessRunner:
    def __init__(self, max_output_bytes: int = 200_000):
        self.max_output_bytes = max_output_bytes

    def __call__(self, command: str, cwd: Path, timeout_s: float) -> CommandResult:
        start = time.monotonic()
        try:
            proc = subprocess.run(
                command,
                cwd=str(cwd),
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            out = proc.stdout or ""
            err = proc.stderr or ""
            timed_out = False
            rc = proc.returncode
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", "replace")
            err = (exc.stderr or "") if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", "replace")
            timed_out = True
            rc = -1
        out = out[: self.max_output_bytes]
        err = err[: self.max_output_bytes]
        return CommandResult(command, rc, out, err, timed_out, time.monotonic() - start)


@dataclass
class WorkspaceInspection:
    path: str
    exists: bool
    is_dir: bool
    readable: bool
    file_count: int
    total_bytes: int
    project_type: str
    has_git: bool
    test_dirs: list[str]
    sample_files: list[str]
    notes: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.exists and self.is_dir and self.readable

    def as_dict(self) -> dict:
        return asdict(self)


def _detect_project_type(files: Sequence[str]) -> str:
    names = {Path(f).name.lower() for f in files}
    if "pyproject.toml" in names or "setup.py" in names:
        return "python"
    if "package.json" in names:
        return "node"
    if "cargo.toml" in names:
        return "rust"
    if "go.mod" in names:
        return "go"
    if any(f.endswith(".py") for f in files):
        return "python"
    return "unknown"


def inspect_workspace(
    path: Path | str,
    max_files: int = 300,
    max_file_bytes: int = 2_000_000,
    max_total_bytes: int = 50_000_000,
) -> WorkspaceInspection:
    p = Path(path).expanduser()
    notes: list[str] = []
    if not p.exists():
        return WorkspaceInspection(str(p), False, False, False, 0, 0, "unknown", False, [], [], ["workspace does not exist"])
    if not p.is_dir():
        return WorkspaceInspection(str(p), True, False, False, 0, 0, "unknown", False, [], [], ["path is not a directory"])
    try:
        readable = bool(p.stat().st_mode)
        entries = sorted(p.iterdir(), key=lambda x: x.name)
    except OSError as exc:
        return WorkspaceInspection(str(p), True, True, False, 0, 0, "unknown", False, [], [], [f"cannot read: {exc}"])

    files: list[str] = []
    total = 0
    test_dirs: set[str] = set()
    skipped = 0
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_file():
            try:
                size = entry.stat().st_size
            except OSError:
                continue
            if size > max_file_bytes:
                skipped += 1
                continue
            total += size
            if total > max_total_bytes:
                notes.append("workspace exceeds size bound; inspection is partial")
                break
            files.append(entry.name)
            if len(files) >= max_files:
                notes.append(f"more than {max_files} files; inspection truncated")
                break
        elif entry.is_dir():
            if entry.name.lower() in ("test", "tests", "__tests__", "spec"):
                test_dirs.add(entry.name)

    if skipped:
        notes.append(f"{skipped} large file(s) skipped")
    has_git = (p / ".git").exists()
    return WorkspaceInspection(
        path=str(p),
        exists=True,
        is_dir=True,
        readable=readable,
        file_count=len(files),
        total_bytes=total,
        project_type=_detect_project_type(files),
        has_git=has_git,
        test_dirs=sorted(test_dirs),
        sample_files=files[:20],
        notes=notes,
    )


@dataclass
class Edit:
    path: str
    old_text: str
    new_text: str
    description: str = ""

    def preview(self) -> str:
        old_lines = self.old_text.splitlines() or [""]
        new_lines = self.new_text.splitlines() or [""]
        lines = [f"--- a/{self.path}", f"+++ b/{self.path}"]
        for line in old_lines:
            lines.append("- " + line)
        for line in new_lines:
            lines.append("+ " + line)
        return "\n".join(lines)

    def validate(self) -> None:
        if not self.path:
            raise ValueError("edit requires a path")
        if self.old_text == self.new_text:
            raise ValueError("edit makes no change")

    def apply(self, root: Path, backup_dir: Path) -> Path:
        self.validate()
        target = (root / self.path).resolve()
        root_resolved = root.resolve()
        if root_resolved not in target.parents and target != root_resolved:
            raise ValueError("edit path escapes the workspace")
        if not target.exists():
            raise FileNotFoundError(self.path)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / (target.name + ".bak")
        shutil.copy2(target, backup)
        text = target.read_text(encoding="utf-8")
        if self.old_text not in text:
            raise ValueError("old_text not found in file")
        updated = text.replace(self.old_text, self.new_text, 1)
        target.write_text(updated, encoding="utf-8")
        return backup


@dataclass
class PlanStep:
    id: str
    kind: str  # inspect | read | edit | command | test | verify
    description: str
    status: str = "pending"  # pending | needs_approval | running | done | failed | cancelled
    command: str | None = None
    target: str | None = None
    edit: Edit | None = None
    risk: RiskLevel = RiskLevel.SAFE_READ
    result: str = ""
    duration_s: float = 0.0

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class BuilderEvent:
    kind: str  # progress | step_status | approval_required | finished | error
    step_id: str
    message: str
    progress: float = 0.0


class ProjectBuilder:
    """Stateful, bounded project workflow. One builder per project."""

    def __init__(
        self,
        policy: ActionPolicy | None = None,
        runner: CommandRunner | None = None,
        max_steps: int = 25,
        command_timeout_s: float = 120.0,
        on_event: Callable[[BuilderEvent], None] | None = None,
    ) -> None:
        self.policy = policy or ActionPolicy()
        self.runner = runner or SubprocessRunner()
        self.max_steps = max(1, int(max_steps))
        self.command_timeout_s = command_timeout_s
        self._on_event = on_event
        self.workspace: Path | None = None
        self.inspection: WorkspaceInspection | None = None
        self.steps: list[PlanStep] = []
        self.current_index = -1
        self.cancelled = False
        self._backup_dir: Path | None = None
        self._backups: list[tuple[Path, Path]] = []  # (original, backup)

    # -- lifecycle ---------------------------------------------------------
    def select_workspace(self, path: Path | str) -> WorkspaceInspection:
        inspection = inspect_workspace(path)
        self.inspection = inspection
        if not inspection.valid:
            raise ValueError("; ".join(inspection.notes) or "invalid workspace")
        self.workspace = Path(inspection.path)
        self._backup_dir = Path(tempfile.mkdtemp(prefix="adesuwa-backups-"))
        self.steps = []
        self.current_index = -1
        self.cancelled = False
        self._backups = []
        return inspection

    def plan(self, goal: str) -> list[PlanStep]:
        if self.workspace is None:
            raise RuntimeError("select a workspace first")
        steps: list[PlanStep] = []
        steps.append(PlanStep(uuid.uuid4().hex, "inspect", f"Inspect {self.workspace}"))
        steps.append(PlanStep(uuid.uuid4().hex, "read", "Review relevant source and tests"))
        # Detect a target filename mentioned in the goal.
        target = self._detect_target(goal)
        if target:
            steps.append(
                PlanStep(
                    uuid.uuid4().hex,
                    "edit",
                    f"Edit {target} to address: {goal}",
                    target=target,
                    edit=Edit(target, "", "", goal),
                    risk=RiskLevel.SAFE_WRITE,
                )
            )
        if self.inspection and self.inspection.project_type == "python":
            steps.append(PlanStep(uuid.uuid4().hex, "test", "Run the Python test suite", command="python3 -m pytest -q"))
        else:
            steps.append(PlanStep(uuid.uuid4().hex, "test", "Run available tests", command="python3 -m pytest -q"))
        steps.append(PlanStep(uuid.uuid4().hex, "verify", "Verify results and compilation"))
        self.steps = steps[: self.max_steps]
        self.current_index = -1
        return self.steps

    def _detect_target(self, goal: str) -> str | None:
        import re

        m = re.search(r"([\w./-]+\.(?:py|js|ts|json|md|toml|txt|html|css))", goal)
        return m.group(1) if m else None

    def preview_step(self, index: int) -> str:
        step = self._step(index)
        if step.kind == "edit" and step.edit is not None:
            if not step.edit.old_text and not step.edit.new_text:
                return f"Edit planned for {step.edit.path}. Supply old_text/new_text before execution."
            return step.edit.preview()
        if step.command:
            return f"Command: {step.command}\nRisk: {self.policy.check(step.command).level.value}"
        return step.description

    def approve_step(self, index: int) -> None:
        step = self._step(index)
        if step.command:
            self.policy.approve(step.command)
        elif step.kind == "edit":
            # Edits are consequential; record an approval token for the step.
            self.policy.approve(f"edit:{step.target}")
        step.status = "pending"

    def execute_step(self, index: int) -> PlanStep:
        step = self._step(index)
        if self.cancelled:
            step.status = "cancelled"
            return step
        if self.workspace is None:
            raise RuntimeError("no workspace")
        step.status = "running"
        self.current_index = index
        self._emit("step_status", step.id, f"running: {step.description}", self._progress(index))
        start = time.monotonic()
        try:
            if step.kind == "edit":
                self._execute_edit(step)
            elif step.kind == "test":
                self._execute_command_step(step)
            elif step.kind == "verify":
                self._execute_verify(step)
            else:
                if step.command:
                    self._execute_command_step(step)
                else:
                    step.result = "inspected"
            step.status = "done"
        except _ApprovalRequired as exc:
            step.status = "needs_approval"
            step.result = str(exc)
            self._emit("approval_required", step.id, step.result, self._progress(index))
            return step
        except _Cancelled as exc:
            step.status = "cancelled"
            step.result = str(exc)
            return step
        except Exception as exc:  # noqa: BLE001 - report to UI
            step.status = "failed"
            step.result = str(exc)
            self._emit("error", step.id, step.result, self._progress(index))
            return step
        step.duration_s = time.monotonic() - start
        self._emit("step_status", step.id, f"done: {step.description}", self._progress(index))
        return step

    def _execute_edit(self, step: PlanStep) -> None:
        assert step.edit is not None and self.workspace is not None and self._backup_dir is not None
        if not step.edit.old_text or not step.edit.new_text:
            raise _ApprovalRequired("edit needs old_text/new_text content")
        if not self.policy.is_approved(f"edit:{step.target}"):
            raise _ApprovalRequired(f"edit of {step.target} requires approval")
        self._check_cancelled()
        backup = step.edit.apply(self.workspace, self._backup_dir)
        self._backups.append((self.workspace / step.edit.path, backup))
        step.result = f"edited {step.edit.path}"

    def _execute_command_step(self, step: PlanStep) -> None:
        assert step.command is not None and self.workspace is not None
        decision = self.policy.check(step.command)
        if decision.needs_approval and not self.policy.is_approved(step.command):
            raise _ApprovalRequired(f"command requires approval: {step.command}")
        self._check_cancelled()
        result = self.runner(step.command, self.workspace, self.command_timeout_s)
        step.result = result.stdout.strip() or result.stderr.strip()
        if not result.ok:
            raise RuntimeError(
                f"command failed (rc={result.returncode}, timed_out={result.timed_out}): {step.result[:400]}"
            )

    def _execute_verify(self, step: PlanStep) -> None:
        assert self.workspace is not None
        self._check_cancelled()
        compile_cmd = "python3 -m compileall -q ."
        decision = self.policy.check(compile_cmd)
        if decision.needs_approval and not self.policy.is_approved(compile_cmd):
            raise _ApprovalRequired(f"verification command requires approval: {compile_cmd}")
        result = self.runner(compile_cmd, self.workspace, self.command_timeout_s)
        if not result.ok:
            raise RuntimeError(f"compile check failed: {result.stderr[:400]}")
        step.result = "compile check passed"

    def run_tests(self) -> CommandResult:
        if self.workspace is None:
            raise RuntimeError("no workspace")
        command = "python3 -m pytest -q"
        if not self.policy.is_approved(command):
            # Tests are read-only, so the policy auto-allows them.
            decision = self.policy.check(command)
            if decision.needs_approval:
                raise _ApprovalRequired(f"test command requires approval: {command}")
        return self.runner(command, self.workspace, self.command_timeout_s)

    def verify(self) -> "VerifyResult":
        checks: list[tuple[str, bool, str]] = []
        if self.workspace is None:
            return VerifyResult(False, checks, "no workspace")
        try:
            compile_result = self.runner("python3 -m compileall -q .", self.workspace, self.command_timeout_s)
            checks.append(("compileall", compile_result.ok, compile_result.stderr[:200]))
        except Exception as exc:  # noqa: BLE001
            checks.append(("compileall", False, str(exc)))
        test_result = None
        try:
            test_result = self.run_tests()
            checks.append(("tests", test_result.ok, (test_result.stdout or test_result.stderr)[-200:]))
        except Exception as exc:  # noqa: BLE001
            checks.append(("tests", False, str(exc)))
        passed = all(ok for _, ok, _ in checks)
        return VerifyResult(passed, checks, "ok" if passed else "verification failed")

    def rollback(self) -> int:
        restored = 0
        for original, backup in reversed(self._backups):
            try:
                shutil.copy2(backup, original)
                restored += 1
            except OSError:
                continue
        self._backups.clear()
        return restored

    def cancel(self) -> None:
        self.cancelled = True

    def reset_cancel(self) -> None:
        self.cancelled = False

    def _check_cancelled(self) -> None:
        if self.cancelled:
            raise _Cancelled("cancelled by user")

    def _step(self, index: int) -> PlanStep:
        if not (0 <= index < len(self.steps)):
            raise IndexError(f"no step {index}")
        return self.steps[index]

    def _progress(self, index: int) -> float:
        if not self.steps:
            return 0.0
        return round((index + 1) / len(self.steps), 3)

    def _emit(self, kind: str, step_id: str, message: str, progress: float) -> None:
        if self._on_event is not None:
            self._on_event(BuilderEvent(kind, step_id, message, progress))

    def cleanup(self) -> None:
        if self._backup_dir is not None:
            shutil.rmtree(self._backup_dir, ignore_errors=True)
            self._backup_dir = None


class _ApprovalRequired(Exception):
    pass


class _Cancelled(Exception):
    pass


@dataclass
class VerifyResult:
    passed: bool
    checks: list[tuple[str, bool, str]]
    message: str

    def as_dict(self) -> dict:
        return {"passed": self.passed, "checks": list(self.checks), "message": self.message}

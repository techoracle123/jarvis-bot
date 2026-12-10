"""Main HUD window.

All widget access happens here on the Qt main thread. Workers emit signals;
this window connects them to slots. Voice commands are applied here after the
CommandWorker parses them off-thread.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import save_settings
from ..core.session import Mode
from ..core.voice_commands import CommandType, command_help
from .centrepiece import create_centrepiece
from .floating_face import FloatingHologram
from .panels import (
    DiagnosticsDialog,
    MemoryPanel,
    NotesPanel,
    ProjectPanel,
    ProviderBadge,
    TasksPanel,
    TradingPanel,
)
from .signals import StyleSignals, WorkerSignals
from .theme import themes

PAGE_HUD = 0
PAGE_TRADING = 1
PAGE_PROJECT = 2
PAGE_MEMORY = 3
PAGE_TASKS = 4


class MainWindow(QMainWindow):
    # Signals used to hand work to worker threads (connected by main.py).
    say_requested = pyqtSignal(str)
    speech_interrupt_requested = pyqtSignal()
    routine_start_requested = pyqtSignal(str)
    routine_stop_requested = pyqtSignal()
    reminder_requested = pyqtSignal(str, float)
    focus_start_requested = pyqtSignal(float)
    focus_stop_requested = pyqtSignal()
    backtest_requested = pyqtSignal(str, str, int, int)
    builder_step_requested = pyqtSignal(int)
    builder_cancel_requested = pyqtSignal()
    builder_verify_requested = pyqtSignal()
    builder_rollback_requested = pyqtSignal()

    def __init__(self, runtime, parent: QWidget | None = None):
        super().__init__(parent)
        self.rt = runtime
        self.signals: WorkerSignals = runtime.signals
        self.style_signals: StyleSignals = runtime.style_signals
        self._expression = "neutral"
        self._status_text = "idle"
        self._pending_return_to_listen_only = False
        self._hologram: FloatingHologram | None = None
        self._diag_dialog: DiagnosticsDialog | None = None

        self.setWindowTitle("Adesuwa")
        self.resize(1180, 760)

        central = QWidget()
        root = QHBoxLayout(central)
        root.addWidget(self._build_left(), 1)
        root.addWidget(self._build_center(), 3)
        self.setCentralWidget(central)
        self._build_actions()

        self._connect_signals()
        self._apply_mode_page(self.rt.session.state.mode, reason="startup")
        self._emit_style()

        if self.rt.settings.listen_only_on_start:
            self.rt.session.transition(Mode.LISTEN_ONLY, reason="setting")
        self._apply_mode_page(self.rt.session.state.mode, reason="startup")
        self._startup_briefing()

    # ------------------------------------------------------------------ UI
    def _build_left(self) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)

        self.provider_badge = ProviderBadge()
        layout.addWidget(self.provider_badge)

        self.mode_label = QLineEdit("mode: normal")
        self.mode_label.setReadOnly(True)
        self.mode_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.mode_label)

        self.status_label = QLineEdit("status: idle")
        self.status_label.setReadOnly(True)
        layout.addWidget(self.status_label)

        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setPlaceholderText("transcript")
        self.transcript.setMaximumBlockCount(200)
        layout.addWidget(self.transcript, 1)

        self.notes_panel = NotesPanel()
        self.notes_panel.clear_btn.clicked.connect(self._clear_notes)
        self.notes_panel.recap_btn.clicked.connect(self._recap_notes)
        layout.addWidget(self.notes_panel)

        self._build_mode_buttons(layout)
        return box

    def _build_mode_buttons(self, layout: QVBoxLayout) -> None:
        grid = QHBoxLayout()
        self.btn_listen = QPushButton("Listen only")
        self.btn_listen.setCheckable(True)
        self.btn_teaching = QPushButton("Teaching")
        self.btn_teaching.setCheckable(True)
        self.btn_trading = QPushButton("Trading")
        self.btn_project = QPushButton("Project")
        for b in (self.btn_listen, self.btn_teaching, self.btn_trading, self.btn_project):
            b.clicked.connect(self._mode_button_clicked)
            grid.addWidget(b)
        layout.addLayout(grid)

        grid2 = QHBoxLayout()
        self.centrepiece_combo = QComboBox()
        self.centrepiece_combo.addItems(["face", "arc_reactor", "deck_core"])
        self.centrepiece_combo.currentTextChanged.connect(self._centrepiece_changed)
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(themes())
        self.theme_combo.setCurrentText(self.rt.settings.theme)
        self.theme_combo.currentTextChanged.connect(self._theme_changed)
        grid2.addWidget(self.centrepiece_combo)
        grid2.addWidget(self.theme_combo)
        layout.addLayout(grid2)

        row = QHBoxLayout()
        self.btn_floating = QPushButton("Floating")
        self.btn_floating.setCheckable(True)
        self.btn_floating.setChecked(self.rt.settings.floating_hologram)
        self.btn_floating.clicked.connect(self._toggle_floating)
        self.btn_diagnostics = QPushButton("Diagnostics")
        self.btn_diagnostics.clicked.connect(self._show_diagnostics)
        self.btn_help = QPushButton("Help")
        self.btn_help.clicked.connect(lambda: self._say(command_help()))
        row.addWidget(self.btn_floating)
        row.addWidget(self.btn_diagnostics)
        row.addWidget(self.btn_help)
        layout.addLayout(row)

    def _build_center(self) -> QWidget:
        self.stack = QStackedWidget()

        hud = QWidget()
        hud_layout = QVBoxLayout(hud)
        self.centrepiece = create_centrepiece(self.rt.settings.centrepiece)
        self.centrepiece.set_palette_name(self.rt.settings.theme)
        hud_layout.addWidget(self.centrepiece, 1, Qt.AlignmentFlag.AlignCenter)
        self.hud_status = QLabel("Adesuwa")
        self.hud_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hud_layout.addWidget(self.hud_status)
        self.stack.addWidget(hud)

        self.trading_panel = TradingPanel(self.rt.journal)
        self.trading_panel.run_requested.connect(self.backtest_requested.emit)
        self.trading_panel.open_paper_requested.connect(self._open_paper)
        self.trading_panel.close_paper_requested.connect(self._close_paper)
        self.trading_panel.review_requested.connect(self._review_paper)
        self.stack.addWidget(self.trading_panel)

        self.project_panel = ProjectPanel()
        self.project_panel.select_requested.connect(self._select_workspace)
        self.project_panel.inspect_requested.connect(self._inspect_workspace)
        self.project_panel.plan_requested.connect(self._plan_project)
        self.project_panel.preview_requested.connect(self._preview_step)
        self.project_panel.approve_requested.connect(self._approve_step)
        self.project_panel.run_requested.connect(self.builder_step_requested.emit)
        self.project_panel.cancel_requested.connect(self.builder_cancel_requested.emit)
        self.project_panel.rollback_requested.connect(self.builder_rollback_requested.emit)
        self.project_panel.verify_requested.connect(self.builder_verify_requested.emit)
        self.stack.addWidget(self.project_panel)

        self.memory_panel = MemoryPanel(self.rt.memory)
        self.memory_panel.delete_requested.connect(self._delete_memory)
        self.memory_panel.clear_requested.connect(self._clear_memory_category)
        self.memory_panel.refresh_requested.connect(self.memory_panel.refresh)
        self.stack.addWidget(self.memory_panel)

        self.tasks_panel = TasksPanel(self.rt.tasks)
        self.tasks_panel.add_requested.connect(self._add_task)
        self.tasks_panel.start_requested.connect(self._start_task)
        self.tasks_panel.complete_requested.connect(self._complete_task)
        self.tasks_panel.cancel_requested.connect(self._cancel_task)
        self.tasks_panel.clear_finished_requested.connect(self._clear_finished_tasks)
        self.stack.addWidget(self.tasks_panel)

        return self.stack

    def _build_actions(self) -> None:
        bar = self.addToolBar("Adesuwa")
        bar.setMovable(False)
        act_diag = QAction("Diagnostics", self)
        act_diag.triggered.connect(self._show_diagnostics)
        bar.addAction(act_diag)
        act_float = QAction("Floating hologram", self)
        act_float.triggered.connect(self._toggle_floating)
        bar.addAction(act_float)
        act_news = QAction("News", self)
        act_news.triggered.connect(lambda: self._on_command(CommandType.NEWS.value, {}))
        bar.addAction(act_news)
        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(QApplication.instance().quit)
        bar.addAction(act_quit)

    def _connect_signals(self) -> None:
        s = self.signals
        s.transcript.connect(self._on_transcript)
        s.command_ready.connect(self._on_command)
        s.notes_changed.connect(self._refresh_notes)
        s.interruption.connect(self._on_interruption)
        s.audio_level.connect(self._on_audio_level)
        s.vad_state.connect(lambda active: self._set_expression("listening" if active else self._expression))
        s.speech_event.connect(self._on_speech_event)
        s.routine_event.connect(lambda kind, msg: self._set_status(f"{kind}: {msg}"))
        s.reminder_due.connect(lambda rid, text: self._set_status(f"reminder: {text}"))
        s.focus_state.connect(lambda active, remaining: self._set_status(
            "focus active" if active else "focus ended"
        ))
        s.trading_result.connect(self._on_trading_result)
        s.trading_error.connect(lambda msg: self._set_status(f"trading error: {msg}"))
        s.builder_event.connect(self._on_builder_event)
        s.memories_changed.connect(self.memory_panel.refresh)
        s.tasks_changed.connect(self.tasks_panel.refresh)
        s.diagnostics_ready.connect(self._show_diagnostics_report)
        s.error.connect(lambda msg: self._set_status(f"error: {msg}"))

    # -------------------------------------------------------------- status
    def _set_status(self, text: str) -> None:
        self._status_text = text
        self.status_label.setText(f"status: {text}")
        self.provider_badge.set_state(self.rt.session.state.provider_transmission)
        self._emit_style()

    def _set_expression(self, expression: str) -> None:
        self._expression = expression
        self.centrepiece.set_expression(expression)
        self._emit_style()

    def _emit_style(self) -> None:
        self.style_signals.style_changed.emit(
            self.rt.settings.centrepiece,
            self.rt.settings.theme,
            self._expression,
            self._status_text,
        )

    def _update_mode_label(self) -> None:
        mode = self.rt.session.state.mode
        self.mode_label.setText(f"mode: {mode.value}")
        self.provider_badge.set_state(self.rt.session.state.provider_transmission)
        self.btn_listen.setChecked(mode is Mode.LISTEN_ONLY)
        self.btn_teaching.setChecked(mode is Mode.TEACHING)
        self.btn_trading.setChecked(mode is Mode.TRADING)
        self.btn_project.setChecked(mode is Mode.PROJECT_BUILDER)

    def _apply_mode_page(self, mode: Mode, reason: str = "") -> None:
        if mode is Mode.TRADING:
            self.stack.setCurrentIndex(PAGE_TRADING)
            self.trading_panel.refresh_journal()
            self._set_status("trading mode (read-only)")
        elif mode is Mode.PROJECT_BUILDER:
            self.stack.setCurrentIndex(PAGE_PROJECT)
            self._set_status("project builder")
        else:
            self.stack.setCurrentIndex(PAGE_HUD)
            if mode is Mode.LISTEN_ONLY:
                self._set_status("listen-only: silent, tools blocked")
            elif mode is Mode.TEACHING:
                self._set_status("teaching mode")
            else:
                self._set_status("normal")
        self._update_mode_label()

    def _mode_button_clicked(self) -> None:
        sender = self.sender()
        if sender is self.btn_listen:
            mode = Mode.LISTEN_ONLY if not self.rt.session.state.mode.is_silent else Mode.NORMAL
        elif sender is self.btn_teaching:
            mode = Mode.TEACHING if self.rt.session.state.mode is not Mode.TEACHING else Mode.LISTEN_ONLY
        elif sender is self.btn_trading:
            mode = Mode.TRADING if self.rt.session.state.mode is not Mode.TRADING else Mode.NORMAL
        else:
            mode = Mode.PROJECT_BUILDER if self.rt.session.state.mode is not Mode.PROJECT_BUILDER else Mode.NORMAL
        self._transition(mode, reason="button")

    def _transition(self, mode: Mode, reason: str) -> None:
        try:
            transition = self.rt.session.transition(mode, reason=reason)
        except ValueError:
            return
        if transition is None:
            self._apply_mode_page(mode, reason=reason)
            return
        if mode is Mode.LISTEN_ONLY:
            self.speech_interrupt_requested.emit()
        self._apply_mode_page(mode, reason=reason)
        self._emit_style()

    # ------------------------------------------------------------- speech
    def _say(self, text: str, expression: str = "speaking") -> None:
        if not text:
            return
        if not self.rt.session.speak_allowed():
            return
        self._set_expression(expression)
        self.say_requested.emit(text)

    def _on_speech_event(self, kind: str, text: str, chunks: int) -> None:
        if kind in ("started",):
            self._set_expression("speaking")
        elif kind in ("done", "interrupted"):
            if self._pending_return_to_listen_only and kind == "done":
                self._pending_return_to_listen_only = False
                self.rt.teaching.stop()
                self._transition(Mode.LISTEN_ONLY, reason="teaching answer complete")
            self._set_expression("neutral")

    # --------------------------------------------------------- transcript
    def _on_transcript(self, kind: str, text: str) -> None:
        if not text:
            return
        prefix = "…" if kind == "partial" else "you:"
        self.transcript.appendPlainText(f"{prefix} {text}")
        self.rt.session.state.last_user_utterance = text

    # ----------------------------------------------------------- commands
    def _on_command(self, cmd_value: str, args: dict) -> None:
        try:
            cmd = CommandType(cmd_value)
        except ValueError:
            cmd = CommandType.UNKNOWN
        raw = str(args.get("raw", ""))
        session = self.rt.session

        if cmd is CommandType.UNKNOWN:
            if session.state.mode is Mode.TEACHING:
                self._answer_classroom(raw)
                return
            if session.state.mode is Mode.LISTEN_ONLY and raw:
                # Classroom speech is captured in RAM only; it is never
                # persisted unless the user explicitly asks to remember it.
                self.rt.notes.add(raw)
                self._refresh_notes()
                self.signals.notes_changed.emit()
            return

        # Listen-only blocks tools. Mode-control and recap commands still work.
        allowed_when_silent = {
            CommandType.WAKE,
            CommandType.ENTER_LISTEN_ONLY,
            CommandType.EXIT_LISTEN_ONLY,
            CommandType.RECAP,
            CommandType.CLEAR_NOTES,
            CommandType.ENTER_TEACHING,
            CommandType.EXIT_TEACHING,
            CommandType.STOP,
        }
        if session.state.mode is Mode.LISTEN_ONLY and cmd not in allowed_when_silent:
            self._set_status("tools blocked in listen-only")
            return

        if cmd is CommandType.WAKE:
            self._set_status("listening")
            return
        if cmd is CommandType.ENTER_LISTEN_ONLY:
            self._transition(Mode.LISTEN_ONLY, reason="voice")
            return
        if cmd is CommandType.EXIT_LISTEN_ONLY:
            self._transition(Mode.NORMAL, reason="voice")
            self._say("I'm listening.")
            return
        if cmd is CommandType.RECAP:
            self._recap_notes()
            return
        if cmd is CommandType.CLEAR_NOTES:
            self._clear_notes()
            return
        if cmd is CommandType.ENTER_TEACHING:
            self.rt.teaching.start(return_mode=Mode.LISTEN_ONLY)
            self._transition(Mode.TEACHING, reason="voice")
            self._say("Teaching mode. Ask me.")
            return
        if cmd is CommandType.EXIT_TEACHING:
            self.rt.teaching.stop()
            self._transition(Mode.LISTEN_ONLY, reason="voice")
            return
        if cmd is CommandType.SWITCH_TRADING:
            self._transition(Mode.TRADING, reason="voice")
            self._say("Trading mode. Read-only.", expression="happy")
            return
        if cmd is CommandType.CLOSE_TRADING:
            self._transition(Mode.NORMAL, reason="voice")
            return
        if cmd is CommandType.OPEN_PROJECT_BUILDER:
            self._transition(Mode.PROJECT_BUILDER, reason="voice")
            self._say("Project builder. Select a workspace.", expression="happy")
            return
        if cmd is CommandType.CLOSE_PROJECT_BUILDER:
            self._transition(Mode.NORMAL, reason="voice")
            return
        if cmd is CommandType.START_ROUTINE:
            name = str(args.get("name") or "morning").strip() or "morning"
            self.routine_start_requested.emit(name)
            return
        if cmd is CommandType.STOP_ROUTINE:
            self.routine_stop_requested.emit()
            return
        if cmd is CommandType.SET_REMINDER:
            text = str(args.get("text") or raw).strip()
            delay = self._reminder_delay(text)
            self.reminder_requested.emit(text, delay)
            self._say(f"Reminder set: {text}", expression="happy")
            return
        if cmd is CommandType.START_FOCUS:
            minutes = float(args.get("minutes") or 25)
            self.focus_start_requested.emit(minutes)
            self._say(f"Focus for {int(minutes)} minutes.", expression="happy")
            return
        if cmd is CommandType.STOP_FOCUS:
            self.focus_stop_requested.emit()
            return
        if cmd is CommandType.NEWS:
            self._show_news()
            return
        if cmd is CommandType.ENABLE_NEWS:
            self.rt.news.enable()
            self.rt.settings.news_enabled = True
            self._save_settings()
            self._say("News enabled.")
            return
        if cmd is CommandType.DISABLE_NEWS:
            self.rt.news.disable()
            self.rt.settings.news_enabled = False
            self._save_settings()
            self._say("News disabled.")
            return
        if cmd is CommandType.RUN_BACKTEST:
            self.backtest_requested.emit(self.rt.settings.trading_symbol, "ma_cross", 10, 30)
            return
        if cmd is CommandType.SHOW_PAPER:
            self.stack.setCurrentIndex(PAGE_TRADING)
            self.trading_panel.refresh_journal()
            summary = self.rt.journal.summary()
            self._say("Paper journal: " + ", ".join(f"{k} {v}" for k, v in summary.items()))
            return
        if cmd is CommandType.OPEN_PAPER_TRADE:
            trade = self.rt.journal.open(self.rt.settings.trading_symbol, "long", 1.0, 100.0, "voice")
            self.trading_panel.refresh_journal()
            self._say(f"Paper trade opened: {trade.symbol} {trade.side}.")
            return
        if cmd is CommandType.SHOW_DIAGNOSTICS:
            self._show_diagnostics()
            return
        if cmd is CommandType.SHOW_MEMORIES:
            self.stack.setCurrentIndex(PAGE_MEMORY)
            self.memory_panel.refresh()
            self._say("Memories: " + self.rt.memory.summary())
            return
        if cmd is CommandType.DELETE_MEMORY:
            self.stack.setCurrentIndex(PAGE_MEMORY)
            self.memory_panel.refresh()
            self._say("Choose a memory to delete.")
            return
        if cmd is CommandType.TASKS:
            self.stack.setCurrentIndex(PAGE_TASKS)
            self.tasks_panel.refresh()
            self._say("Tasks: " + ", ".join(f"{k} {v}" for k, v in self.rt.tasks.stats().items()))
            return
        if cmd is CommandType.HELP:
            self._say(command_help())
            return
        if cmd is CommandType.STOP:
            self.builder_cancel_requested.emit()
            self.routine_stop_requested.emit()
            self.speech_interrupt_requested.emit()
            self._set_status("stopped")
            return

    def _answer_classroom(self, raw: str) -> None:
        if not raw:
            return
        self.rt.session.record_classroom_question()
        answer = self.rt.teaching.answer(raw)
        self.transcript.appendPlainText(f"adesuwa: {answer.spoken}")
        self._pending_return_to_listen_only = True
        self._say(answer.spoken, expression="happy")
        self._set_status(f"answered ({answer.matched_term or 'unmatched'})")

    def _reminder_delay(self, text: str) -> float:
        import re

        m = re.search(r"(\d+(?:\.\d+)?)\s*(s|sec|seconds|min|minutes|h|hours)", text.lower())
        if not m:
            return 5 * 60.0
        value = float(m.group(1))
        unit = m.group(2)
        factor = 1.0 if unit.startswith("s") else 60.0 if unit.startswith("min") else 3600.0
        return value * factor

    # -------------------------------------------------------------- notes
    def _refresh_notes(self) -> None:
        self.notes_panel.set_notes(self.rt.notes.to_list(), self.rt.notes.recap())

    def _recap_notes(self) -> None:
        recap = self.rt.notes.recap(max_items=5)
        self.notes_panel.set_notes(self.rt.notes.to_list(), recap)
        if self.rt.session.speak_allowed():
            spoken = recap.replace("\n", " ").strip()
            self._say("I heard: " + spoken[:400], expression="happy")
        self._set_status("recap shown (temporary, RAM only)")

    def _clear_notes(self) -> None:
        n = self.rt.notes.clear()
        self._refresh_notes()
        self.signals.notes_changed.emit()
        if self.rt.session.speak_allowed():
            self._say("Notes cleared.")
        self._set_status(f"cleared {n} note(s)")

    # ------------------------------------------------------------- audio
    def _show_news(self) -> None:
        items = self.rt.news.fetch(force=True, limit=5)
        if not items:
            self._say("No news is available right now.")
            return
        titles = [item.title for item in items]
        self.transcript.appendPlainText("news: " + " | ".join(titles))
        if self.rt.session.speak_allowed():
            self._say("News: " + " ".join(titles[:3]), expression="happy")
        self._set_status("news shown (explicit request)")

    def _on_interruption(self, onset: float) -> None:
        self.speech_interrupt_requested.emit()
        self._set_expression("listening")
        self._set_status("interrupted: listening to you")

    def _on_audio_level(self, level: float) -> None:
        self.centrepiece.set_level(level)
        if self._hologram is not None:
            self._hologram.set_level(level)

    # ------------------------------------------------------------ trading
    def _on_trading_result(self, summary: dict) -> None:
        self.trading_panel.show_result(summary)
        self._set_status("backtest complete (read-only)")

    def _open_paper(self, symbol: str, side: str, qty: float, price: float) -> None:
        self.rt.journal.open(symbol, side, qty, price, "gui")
        self.trading_panel.refresh_journal()
        self._set_status("paper trade opened (no live order)")

    def _close_paper(self, trade_id: str) -> None:
        self.rt.journal.close(trade_id, 100.0)
        self.trading_panel.refresh_journal()

    def _review_paper(self, trade_id: str, notes: str) -> None:
        self.rt.journal.review(trade_id, notes)
        self.trading_panel.refresh_journal()

    # ----------------------------------------------------- project builder
    def _select_workspace(self, path: str) -> None:
        try:
            inspection = self.rt.builder.select_workspace(path)
        except ValueError as exc:
            self.project_panel.append_log(f"error: {exc}")
            return
        self.project_panel.show_inspection(inspection.as_dict())
        self.project_panel.append_log(f"selected {inspection.path}")

    def _inspect_workspace(self) -> None:
        if self.rt.builder.inspection is None:
            return
        self.project_panel.show_inspection(self.rt.builder.inspection.as_dict())

    def _plan_project(self, goal: str) -> None:
        try:
            steps = self.rt.builder.plan(goal)
        except Exception as exc:  # noqa: BLE001
            self.project_panel.append_log(f"plan error: {exc}")
            return
        self.project_panel.show_steps([s.as_dict() for s in steps])
        self.project_panel.append_log(f"planned {len(steps)} step(s)")

    def _preview_step(self, index: int) -> None:
        try:
            self.project_panel.show_preview(self.rt.builder.preview_step(index))
        except Exception as exc:  # noqa: BLE001
            self.project_panel.show_preview(f"error: {exc}")

    def _approve_step(self, index: int) -> None:
        try:
            self.rt.builder.approve_step(index)
            self.project_panel.set_step_status(index, "pending")
            self.project_panel.append_log(f"approved step {index}")
        except Exception as exc:  # noqa: BLE001
            self.project_panel.append_log(f"approve error: {exc}")

    def _on_builder_event(self, data: dict) -> None:
        kind = data.get("kind")
        message = data.get("message", "")
        self.project_panel.append_log(f"{kind}: {message}")
        if kind == "step_status":
            # Find step index by id.
            for i, step in enumerate(self.rt.builder.steps):
                if step.id == data.get("step_id"):
                    self.project_panel.set_step_status(i, message.split(":", 1)[0])
        elif kind == "verify":
            self._set_status("verification " + ("passed" if data.get("passed") else "failed"))
        elif kind == "rollback":
            self._set_status(message)

    # ------------------------------------------------------------ memories
    def _delete_memory(self, item_id: str) -> None:
        if self.rt.memory.delete(item_id):
            self.rt.memory.save()
            self.memory_panel.refresh()
            self.signals.memories_changed.emit()

    def _clear_memory_category(self, category: str) -> None:
        self.rt.memory.delete_where(category=category)
        self.rt.memory.save()
        self.memory_panel.refresh()
        self.signals.memories_changed.emit()

    # --------------------------------------------------------------- tasks
    def _add_task(self, title: str) -> None:
        self.rt.tasks.add_task(title)
        self.tasks_panel.refresh()
        self.signals.tasks_changed.emit()

    def _start_task(self, task_id: str) -> None:
        self.rt.tasks.start(task_id)
        self.tasks_panel.refresh()
        self.signals.tasks_changed.emit()

    def _complete_task(self, task_id: str) -> None:
        self.rt.tasks.complete(task_id)
        self.tasks_panel.refresh()
        self.signals.tasks_changed.emit()

    def _cancel_task(self, task_id: str) -> None:
        self.rt.tasks.cancel(task_id)
        self.tasks_panel.refresh()
        self.signals.tasks_changed.emit()

    def _clear_finished_tasks(self) -> None:
        self.rt.tasks.clear_finished()
        self.tasks_panel.refresh()
        self.signals.tasks_changed.emit()

    # --------------------------------------------------------- diagnostics
    def _show_diagnostics(self) -> None:
        from ..core.diagnostics import collect_diagnostics

        report = collect_diagnostics(self.rt.settings, self.rt.session)
        self._show_diagnostics_report(report.as_dict())

    def _show_diagnostics_report(self, report: dict) -> None:
        if self._diag_dialog is None:
            self._diag_dialog = DiagnosticsDialog(report, self)
        else:
            self._diag_dialog.set_report(report)
            self._diag_dialog.show()
        self._diag_dialog.show()

    # ------------------------------------------------------------- floating
    def _toggle_floating(self) -> None:
        if self._hologram is None:
            self._hologram = FloatingHologram(self.rt.settings.centrepiece, self.rt.settings.theme)
            self.style_signals.style_changed.connect(self._hologram.apply_style)
            self._hologram.apply_style(
                self.rt.settings.centrepiece,
                self.rt.settings.theme,
                self._expression,
                self._status_text,
            )
        if self._hologram.isVisible():
            self._hologram.hide()
            self.btn_floating.setChecked(False)
        else:
            self._hologram.show()
            self.btn_floating.setChecked(True)

    def _centrepiece_changed(self, kind: str) -> None:
        self.rt.settings.centrepiece = kind
        self._save_settings()
        # Replace the HUD centrepiece.
        layout = self.centrepiece.parentWidget().layout()
        index = layout.indexOf(self.centrepiece)
        self.centrepiece.deleteLater()
        self.centrepiece = create_centrepiece(kind)
        self.centrepiece.set_palette_name(self.rt.settings.theme)
        self.centrepiece.set_expression(self._expression)
        layout.insertWidget(index, self.centrepiece)
        self._emit_style()

    def _theme_changed(self, theme: str) -> None:
        self.rt.settings.theme = theme
        self._save_settings()
        self.centrepiece.set_palette_name(theme)
        self._emit_style()

    def _save_settings(self) -> None:
        try:
            save_settings(self.rt.settings)
        except ValueError:
            pass

    # ------------------------------------------------------------- startup
    def _startup_briefing(self) -> None:
        text, _items = self.rt.news.startup_briefing()
        if self.rt.session.state.mode is Mode.LISTEN_ONLY:
            return
        self._say("Adesuwa ready. " + text)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._save_settings()
        if self._hologram is not None:
            self._hologram.close()
        self.rt.builder.cleanup()
        super().closeEvent(event)

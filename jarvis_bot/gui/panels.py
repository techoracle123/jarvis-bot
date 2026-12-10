"""Qt panels for memories, tasks, notes, trading, project builder, diagnostics.

Panels expose signals; the main window connects them to core logic. Panels do
not import the core session directly except for read models passed in, keeping
the thread boundary in one place (the window).
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.trading import DISCLAIMER


class ProviderBadge(QWidget):
    """Makes provider transmission state obvious at a glance."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._label = QLineEdit("provider: idle")
        self._label.setReadOnly(True)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)
        self.set_state("idle")

    def set_state(self, state: str) -> None:
        colors = {
            "idle": ("#7c8aa0", "provider: idle"),
            "sending": ("#38e1ff", "provider: SENDING"),
            "receiving": ("#7c5cff", "provider: RECEIVING"),
            "blocked": ("#ff6b81", "provider: BLOCKED (listen-only)"),
        }
        color, text = colors.get(state, colors["idle"])
        self._label.setText(text)
        self._label.setStyleSheet(
            f"QLineEdit {{ background:#0b1220; color:{color}; border:1px solid {color}; "
            f"border-radius:6px; padding:4px 8px; font-weight:600; }}"
        )


class NotesPanel(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        title = QLineEdit("LISTEN-ONLY NOTES (RAM ONLY)")
        title.setReadOnly(True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setPlaceholderText("Nothing heard yet.")
        layout.addWidget(self.view)
        row = QHBoxLayout()
        self.clear_btn = QPushButton("Clear notes")
        self.clear_btn.setToolTip("Voice: 'clear notes'")
        row.addWidget(self.clear_btn)
        self.recap_btn = QPushButton("Recap")
        self.recap_btn.setToolTip("Voice: 'what did you hear'")
        row.addWidget(self.recap_btn)
        layout.addLayout(row)

    def set_notes(self, items: list[dict], recap: str) -> None:
        self.view.setPlainText(recap)
        self._items = items


class MemoryPanel(QWidget):
    delete_requested = pyqtSignal(str)
    clear_requested = pyqtSignal(str)
    refresh_requested = pyqtSignal()

    def __init__(self, store, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        layout = QVBoxLayout(self)
        self.category = QComboBox()
        self.category.addItems(["all", "personal", "preference", "fact", "task", "classroom"])
        self.search = QLineEdit()
        self.search.setPlaceholderText("search memories")
        self.list = QListWidget()
        self.delete_btn = QPushButton("Delete selected")
        self.clear_btn = QPushButton("Clear category")
        self.summary = QLineEdit()
        self.summary.setReadOnly(True)
        layout.addWidget(self.category)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        layout.addWidget(self.summary)
        row = QHBoxLayout()
        row.addWidget(self.delete_btn)
        row.addWidget(self.clear_btn)
        layout.addLayout(row)
        self.delete_btn.clicked.connect(self._delete_selected)
        self.clear_btn.clicked.connect(self._clear_category)
        self.refresh_requested.connect(self.refresh)

    def refresh(self) -> None:
        cat = self.category.currentText()
        query = self.search.text().strip()
        items = self.store.search(query, None if cat == "all" else cat) if query else self.store.list(None if cat == "all" else cat)
        self.list.clear()
        for item in items:
            row = QListWidgetItem(f"[{item.category}] {item.text}")
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            self.list.addItem(row)
        self.summary.setText("categories: " + self.store.summary())

    def _delete_selected(self) -> None:
        row = self.list.currentItem()
        if row is not None:
            self.delete_requested.emit(row.data(Qt.ItemDataRole.UserRole))

    def _clear_category(self) -> None:
        cat = self.category.currentText()
        if cat == "all":
            return
        self.clear_requested.emit(cat)


class TasksPanel(QWidget):
    add_requested = pyqtSignal(str)
    start_requested = pyqtSignal(str)
    complete_requested = pyqtSignal(str)
    cancel_requested = pyqtSignal(str)
    clear_finished_requested = pyqtSignal()

    def __init__(self, manager, parent: QWidget | None = None):
        super().__init__(parent)
        self.manager = manager
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.new_task = QLineEdit()
        self.new_task.setPlaceholderText("new task")
        add = QPushButton("Add")
        add.clicked.connect(lambda: self._add())
        row.addWidget(self.new_task)
        row.addWidget(add)
        layout.addLayout(row)
        self.tasks = QListWidget()
        layout.addWidget(self.tasks)
        controls = QHBoxLayout()
        start = QPushButton("Start")
        complete = QPushButton("Complete")
        cancel = QPushButton("Cancel")
        clear = QPushButton("Clear finished")
        start.clicked.connect(lambda: self._emit_selected(self.start_requested))
        complete.clicked.connect(lambda: self._emit_selected(self.complete_requested))
        cancel.clicked.connect(lambda: self._emit_selected(self.cancel_requested))
        clear.clicked.connect(self.clear_finished_requested.emit)
        for b in (start, complete, cancel, clear):
            controls.addWidget(b)
        layout.addLayout(controls)
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setPlaceholderText("activity history")
        layout.addWidget(self.history)

    def _add(self) -> None:
        text = self.new_task.text().strip()
        if text:
            self.add_requested.emit(text)
            self.new_task.clear()

    def _emit_selected(self, signal) -> None:
        row = self.tasks.currentItem()
        if row is not None:
            signal.emit(row.data(Qt.ItemDataRole.UserRole))

    def refresh(self) -> None:
        self.tasks.clear()
        for t in self.manager.tasks():
            row = QListWidgetItem(f"[{t.status}] {t.title}")
            row.setData(Qt.ItemDataRole.UserRole, t.id)
            self.tasks.addItem(row)
        self.history.setPlainText(
            "\n".join(
                f"{e.action}: {e.detail}" for e in self.manager.history(limit=50)
            )
        )


class TradingPanel(QWidget):
    run_requested = pyqtSignal(str, str, int, int)
    open_paper_requested = pyqtSignal(str, str, float, float)
    close_paper_requested = pyqtSignal(str)
    review_requested = pyqtSignal(str, str)

    def __init__(self, journal, parent: QWidget | None = None):
        super().__init__(parent)
        self.journal = journal
        layout = QVBoxLayout(self)
        banner = QLineEdit("TRADING MODE — READ ONLY")
        banner.setReadOnly(True)
        banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        banner.setStyleSheet("QLineEdit{background:#2a1418;color:#ff8fa3;border:1px solid #ff6b81;border-radius:6px;font-weight:700;}")
        layout.addWidget(banner)

        form = QFormLayout()
        self.symbol = QLineEdit("BTC-USD")
        self.fast = QSpinBox()
        self.fast.setRange(1, 200)
        self.fast.setValue(10)
        self.slow = QSpinBox()
        self.slow.setRange(2, 500)
        self.slow.setValue(30)
        self.strategy = QComboBox()
        self.strategy.addItems(["ma_cross"])
        form.addRow("symbol", self.symbol)
        form.addRow("strategy", self.strategy)
        form.addRow("fast", self.fast)
        form.addRow("slow", self.slow)
        layout.addLayout(form)

        run = QPushButton("Run backtest")
        run.clicked.connect(self._run)
        layout.addWidget(run)
        self.results = QPlainTextEdit()
        self.results.setReadOnly(True)
        self.results.setPlaceholderText("Backtest results appear here.")
        layout.addWidget(self.results)

        layout.addWidget(QLabel_like("Paper journal (no live orders)"))
        self.paper = QTreeWidget()
        self.paper.setHeaderLabels(["id", "symbol", "side", "qty", "entry", "exit", "pnl", "review"])
        layout.addWidget(self.paper)
        row = QHBoxLayout()
        open_btn = QPushButton("Open paper trade")
        close_btn = QPushButton("Close selected")
        review_btn = QPushButton("Review selected")
        open_btn.clicked.connect(self._open)
        close_btn.clicked.connect(self._close_selected)
        review_btn.clicked.connect(self._review_selected)
        for b in (open_btn, close_btn, review_btn):
            row.addWidget(b)
        layout.addLayout(row)
        self.disclaimer = QLineEdit(DISCLAIMER)
        self.disclaimer.setReadOnly(True)
        layout.addWidget(self.disclaimer)

    def _run(self) -> None:
        self.run_requested.emit(
            self.symbol.text().strip() or "BTC-USD",
            self.strategy.currentText(),
            self.fast.value(),
            self.slow.value(),
        )

    def _open(self) -> None:
        symbol = self.symbol.text().strip() or "BTC-USD"
        side, ok = QInputDialog.getItem(self, "Paper trade", "Side", ["long", "short"], 0, False)
        if not ok:
            return
        price, ok = QInputDialog.getDouble(self, "Paper trade", "Entry price", 100.0, 0.01, 1e9, 2)
        if not ok:
            return
        qty, ok = QInputDialog.getDouble(self, "Paper trade", "Quantity", 1.0, 0.0001, 1e9, 4)
        if not ok:
            return
        self.open_paper_requested.emit(symbol, side, qty, price)

    def _close_selected(self) -> None:
        item = self.paper.currentItem()
        if item is not None:
            self.close_paper_requested.emit(item.data(0, Qt.ItemDataRole.UserRole))

    def _review_selected(self) -> None:
        item = self.paper.currentItem()
        if item is not None:
            notes, ok = QInputDialog.getText(self, "Review", "Notes")
            if ok:
                self.review_requested.emit(item.data(0, Qt.ItemDataRole.UserRole), notes)

    def show_result(self, summary: dict) -> None:
        m = summary.get("metrics", {})
        lines = [
            f"{summary.get('strategy')} on {summary.get('symbol')} ({summary.get('bars')} bars)",
            f"total return: {m.get('total_return', 0):+.2%}",
            f"benchmark: {m.get('benchmark_return', 0):+.2%}",
            f"max drawdown: {m.get('max_drawdown', 0):.2%}",
            f"Sharpe: {m.get('sharpe')}",
            f"trades: {m.get('num_trades')} costs: {m.get('total_costs', 0):.2f}",
            summary.get("disclaimer", ""),
        ]
        self.results.setPlainText("\n".join(str(x) for x in lines))

    def refresh_journal(self) -> None:
        self.paper.clear()
        for t in self.journal.trades():
            item = QTreeWidgetItem(
                [
                    t.id[:8],
                    t.symbol,
                    t.side,
                    f"{t.qty:g}",
                    f"{t.entry_price:g}",
                    "" if t.exit_price is None else f"{t.exit_price:g}",
                    f"{t.pnl:+.2f}",
                    t.review,
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, t.id)
            self.paper.addTopLevelItem(item)


class QLabel_like(QLineEdit):
    """Small heading that looks like a label but reuses read-only styling."""

    def __init__(self, text: str):
        super().__init__(text)
        self.setReadOnly(True)
        self.setStyleSheet("QLineEdit{border:none;color:#7c8aa0;font-weight:600;}")


class ProjectPanel(QWidget):
    select_requested = pyqtSignal(str)
    inspect_requested = pyqtSignal()
    plan_requested = pyqtSignal(str)
    preview_requested = pyqtSignal(int)
    approve_requested = pyqtSignal(int)
    run_requested = pyqtSignal(int)
    cancel_requested = pyqtSignal()
    rollback_requested = pyqtSignal()
    verify_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        banner = QLineEdit("PROJECT BUILDER — APPROVAL REQUIRED FOR CONSEQUENTIAL STEPS")
        banner.setReadOnly(True)
        banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(banner)

        row = QHBoxLayout()
        self.workspace = QLineEdit()
        self.workspace.setPlaceholderText("workspace path")
        select = QPushButton("Select")
        inspect = QPushButton("Inspect")
        select.clicked.connect(lambda: self._select())
        inspect.clicked.connect(self.inspect_requested.emit)
        row.addWidget(self.workspace)
        row.addWidget(select)
        row.addWidget(inspect)
        layout.addLayout(row)

        self.inspection = QPlainTextEdit()
        self.inspection.setReadOnly(True)
        layout.addWidget(self.inspection)

        row = QHBoxLayout()
        self.goal = QLineEdit()
        self.goal.setPlaceholderText("goal, e.g. 'edit main.py to add a feature'")
        plan = QPushButton("Plan")
        plan.clicked.connect(lambda: self.plan_requested.emit(self.goal.text().strip()))
        row.addWidget(self.goal)
        row.addWidget(plan)
        layout.addLayout(row)

        self.steps = QTreeWidget()
        self.steps.setHeaderLabels(["#", "kind", "description", "status"])
        layout.addWidget(self.steps)

        controls = QHBoxLayout()
        preview = QPushButton("Preview")
        approve = QPushButton("Approve")
        run = QPushButton("Run step")
        cancel = QPushButton("Cancel")
        rollback = QPushButton("Rollback")
        verify = QPushButton("Verify")
        preview.clicked.connect(lambda: self.preview_requested.emit(self._current()))
        approve.clicked.connect(lambda: self.approve_requested.emit(self._current()))
        run.clicked.connect(lambda: self.run_requested.emit(self._current()))
        cancel.clicked.connect(self.cancel_requested.emit)
        rollback.clicked.connect(self.rollback_requested.emit)
        verify.clicked.connect(self.verify_requested.emit)
        for b in (preview, approve, run, cancel, rollback, verify):
            controls.addWidget(b)
        layout.addLayout(controls)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("step preview / diff")
        layout.addWidget(self.preview)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

    def _select(self) -> None:
        from PyQt6.QtWidgets import QFileDialog

        path = QFileDialog.getExistingDirectory(self, "Select workspace")
        if path:
            self.workspace.setText(path)
            self.select_requested.emit(path)

    def _current(self) -> int:
        item = self.steps.currentItem()
        if item is None:
            return -1
        return int(item.data(0, Qt.ItemDataRole.UserRole))

    def show_inspection(self, data: dict) -> None:
        self.inspection.setPlainText(
            "\n".join(
                [
                    f"path: {data.get('path')}",
                    f"type: {data.get('project_type')}  git: {data.get('has_git')}",
                    f"files: {data.get('file_count')}  bytes: {data.get('total_bytes')}",
                    f"test dirs: {', '.join(data.get('test_dirs') or []) or 'none'}",
                    f"sample: {', '.join((data.get('sample_files') or [])[:8])}",
                ]
            )
        )

    def show_steps(self, steps: list[dict]) -> None:
        self.steps.clear()
        for i, step in enumerate(steps):
            item = QTreeWidgetItem([str(i), step["kind"], step["description"], step["status"]])
            item.setData(0, Qt.ItemDataRole.UserRole, i)
            self.steps.addTopLevelItem(item)

    def set_step_status(self, index: int, status: str) -> None:
        item = self.steps.topLevelItem(index)
        if item is not None:
            item.setText(3, status)

    def show_preview(self, text: str) -> None:
        self.preview.setPlainText(text)

    def append_log(self, text: str) -> None:
        self.log.appendPlainText(text)


class DiagnosticsDialog(QDialog):
    def __init__(self, report: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Adesuwa diagnostics")
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        layout.addWidget(self.text)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self.set_report(report)

    def set_report(self, report: dict) -> None:
        lines = [
            f"app version: {report.get('app_version')}",
            f"python: {report.get('python')}",
            f"platform: {report.get('platform')}",
            f"qt: {report.get('qt', {}).get('status')} {report.get('qt', {}).get('version') or ''}".rstrip(),
            f"audio backend: {report.get('audio', {}).get('backend')}",
        ]
        for c in report.get("checks", []):
            lines.append(f"[{'ok' if c.get('ok') else 'FAIL'}] {c.get('name')}: {c.get('detail')}")
        for n in report.get("notes", []):
            lines.append(f"note: {n}")
        self.text.setPlainText("\n".join(lines))

"""A transparent, draggable desktop face companion with hover controls."""
from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QPainter
from PyQt6.QtWidgets import QApplication, QToolButton, QWidget

from gui.theme import C, _read_full_config


class FloatingFaceWindow(QWidget):
    """A face-only top-level window; transparent everywhere outside the face."""

    visibility_changed = pyqtSignal(bool)
    mute_clicked = pyqtSignal()
    quiet_clicked = pyqtSignal()
    interrupt_clicked = pyqtSignal()
    open_clicked = pyqtSignal()

    def __init__(self, avatar, parent=None):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self._avatar = avatar
        self._drag_offset: QPoint | None = None
        self._resize_anchor: tuple[QPoint, int, int] | None = None
        self._shutdown = False
        self._state = "LISTENING"
        self._muted = False
        self.setWindowTitle("Adesuwa floating face")
        self.setMinimumSize(150, 170)
        self.setMaximumSize(440, 500)
        self.resize(220, 250)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip("Drag the face to move · hover for controls · drag lower-right to resize")

        self._controls: list[QToolButton] = []
        controls = (
            ("MIC", "Toggle microphone", self.mute_clicked.emit),
            ("QUIET", "Toggle quiet listening", self.quiet_clicked.emit),
            ("STOP", "Interrupt Adesuwa", self.interrupt_clicked.emit),
            ("OPEN", "Open the full Adesuwa window", self.open_clicked.emit),
            ("−", "Make the floating face smaller", lambda: self._resize_by(-20)),
            ("+", "Make the floating face larger", lambda: self._resize_by(20)),
            ("×", "Hide the floating face", self.hide),
        )
        for label, tip, callback in controls:
            button = QToolButton(self)
            button.setText(label)
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoRaise(True)
            button.setStyleSheet(
                f"QToolButton {{ color: {C.WHITE}; background: rgba(0,8,14,175); "
                f"border: 1px solid rgba(0,212,255,110); border-radius: 8px; "
                f"padding: 4px 7px; font-size: 11px; font-weight: bold; }}"
                f"QToolButton:hover {{ color: {C.PRI}; border-color: {C.PRI}; "
                f"background: rgba(0,18,28,220); }}"
            )
            button.clicked.connect(callback)
            button.hide()
            self._controls.append(button)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_geometry)
        self._animation_timer = QTimer(self)
        self._animation_timer.timeout.connect(self.update)
        self._animation_timer.start(33)

        self._restore_geometry()
        self._layout_controls()

    def _restore_geometry(self) -> None:
        try:
            saved = (_read_full_config() or {}).get("floating_face_geometry") or {}
            x, y = int(saved["x"]), int(saved["y"])
            w, h = int(saved["w"]), int(saved["h"])
            self.resize(max(150, min(440, w)), max(170, min(500, h)))
            self.move(x, y)
            screen = QApplication.screenAt(self.frameGeometry().center())
            if screen and not screen.availableGeometry().intersects(self.frameGeometry()):
                self._move_to_default_corner()
        except Exception:
            self._move_to_default_corner()

    def _move_to_default_corner(self) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 18, area.bottom() - self.height() - 18)

    def _layout_controls(self) -> None:
        x = max(0, (self.width() - 7 * 44) // 2)
        y = 4
        for button in self._controls:
            button.setGeometry(x, y, 42, 26)
            x += 44
        # Keep the controls on a single light hover row without a panel/backplate.
        if self.width() < 330:
            for i, button in enumerate(self._controls):
                row, col = divmod(i, 4)
                button.setGeometry(4 + col * ((self.width() - 8) // 4), 4 + row * 29,
                                   (self.width() - 12) // 4, 26)

    def show_near_corner(self) -> None:
        """Show the face at its saved position, or the default screen corner."""
        if not self.isVisible():
            # A saved geometry may belong to a monitor that has since been
            # disconnected; keep the recovery path useful when reopened.
            frame = self.frameGeometry()
            screen = QApplication.screenAt(frame.center())
            if screen is None:
                self._move_to_default_corner()
            self.show()
            self.raise_()

    def set_state(self, state: str, muted: bool | None = None) -> None:
        self._state = str(state or "LISTENING").upper()
        if muted is not None:
            self._muted = bool(muted)
        if self._controls:
            self._controls[0].setText("MIC OFF" if self._muted else "MIC ON")
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._avatar is not None:
            radius = min(self.width() * 0.37, (self.height() - 34) * 0.43)
            cy = self.height() * 0.49
            # A natural warm skin/hair palette and faint mesh lines make the
            # desktop face read as a clean portrait rather than a cyan wireframe.
            skin = QColor("#f0c3ad" if self._state in {"SPEAKING", "THINKING"} else "#e5b39a")
            self._avatar.paint(p, self.width() / 2, cy, radius,
                               skin, QColor("#35231f"), QColor("#120b0a"),
                               wire_strength=0.16)
        # A small status light and word sit below the chin; no card, square, or
        # opaque widget background is painted behind the face.
        state_color = (QColor(C.RED) if self._muted else
                       QColor(C.PRI) if self._state == "SPEAKING" else
                       QColor(C.AMB) if self._state == "THINKING" else QColor(C.GREEN))
        status = "MIC OFF" if self._muted else self._state
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(state_color)
        # PyQt6's four-argument drawEllipse takes ints; a float raises
        # TypeError and takes the whole floating window down with it.
        p.drawEllipse(int(self.width() / 2 - 42), int(self.height() - 16), 6, 6)
        p.setPen(state_color)
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(int(self.width() / 2 - 30), int(self.height() - 10), status[:18])
        p.end()

    def enterEvent(self, event):
        for button in self._controls:
            button.show()
            button.raise_()
        super().enterEvent(event)

    def leaveEvent(self, event):
        for button in self._controls:
            button.hide()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if pos.x() >= self.width() - 18 and pos.y() >= self.height() - 18:
                self._resize_anchor = (event.globalPosition().toPoint(), self.width(), self.height())
            else:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = event.globalPosition().toPoint()
        if self._resize_anchor is not None:
            origin, width, height = self._resize_anchor
            self.resize(max(150, min(440, width + point.x() - origin.x())),
                        max(170, min(500, height + point.y() - origin.y())))
            self._layout_controls()
            event.accept()
            return
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(point - self._drag_offset)
            event.accept()
            return
        if self._avatar is not None:
            local = event.position()
            dx = max(-1.0, min(1.0, (local.x() - self.width() / 2) / (self.width() / 2)))
            dy = max(-1.0, min(1.0, (local.y() - self.height() / 2) / (self.height() / 2)))
            self._avatar.glance(dx, dy, 0.55)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None:
            self._drag_offset = None
            self._snap_to_nearest_edge()
        self._resize_anchor = None
        self._save_timer.start(350)
        super().mouseReleaseEvent(event)

    def _resize_by(self, amount: int) -> None:
        self.resize(max(150, min(440, self.width() + amount)),
                    max(170, min(500, self.height() + round(amount * 1.14))))
        self._layout_controls()
        self._save_timer.start(350)

    def _snap_to_nearest_edge(self) -> None:
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        if not screen:
            return
        area = screen.availableGeometry()
        x, y = self.x(), self.y()
        threshold = 24
        if abs(x - area.left()) <= threshold:
            x = area.left()
        elif abs(area.right() - (x + self.width() - 1)) <= threshold:
            x = area.right() - self.width() + 1
        if abs(y - area.top()) <= threshold:
            y = area.top()
        elif abs(area.bottom() - (y + self.height() - 1)) <= threshold:
            y = area.bottom() - self.height() + 1
        self.move(x, y)

    def _save_geometry(self) -> None:
        try:
            from memory.config_manager import update_config
            update_config(floating_face_geometry={
                "x": self.x(), "y": self.y(), "w": self.width(), "h": self.height(),
            })
        except Exception:
            pass

    def showEvent(self, event):
        self._layout_controls()
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        self._save_geometry()
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def closeEvent(self, event):
        # Closing the companion only hides it; the assistant keeps running.
        if self._shutdown:
            event.accept()
        else:
            event.ignore()
            self.hide()

    def shutdown(self):
        self._shutdown = True
        self.close()

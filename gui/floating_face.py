"""A compact, draggable, always-on-top desktop face window."""
from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QPushButton, QWidget

from gui.theme import C, HoloAvatar, qcol


class FloatingFaceWindow(QWidget):
    """Show the same animated face as the HUD in a small desktop companion.

    The avatar instance is shared with HudCanvas, so visemes, gaze, expression,
    and animation stay in sync. The independent top-level window is draggable,
    stays above ordinary app windows, and can be hidden without closing Adesuwa.
    """

    visibility_changed = pyqtSignal(bool)

    def __init__(self, avatar, parent=None):
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self._avatar = avatar
        self._drag_offset: QPoint | None = None
        self._shutdown = False
        self.setWindowTitle("Adesuwa floating face")
        self.setFixedSize(196, 228)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setToolTip("Drag to move · close hides the floating face")

        self._close_button = QPushButton("×", self)
        self._close_button.setToolTip("Hide floating face")
        self._close_button.setFixedSize(26, 26)
        self._close_button.setStyleSheet(
            f"QPushButton {{ color: {C.TEXT_MED}; background: rgba(8,16,24,190); "
            f"border: 1px solid {C.BORDER}; border-radius: 13px; font-size: 18px; }}"
            f"QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; }}"
        )
        self._close_button.clicked.connect(self.hide)
        self._close_button.move(self.width() - 34, 8)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(33)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(70, 220, 255, 125), 1.2))
        p.setBrush(QColor(4, 10, 18, 218))
        p.drawRoundedRect(rect, 18, 18)
        p.setPen(QColor(100, 220, 255, 190))
        p.drawText(14, 25, "ADESUWA")
        if self._avatar is not None:
            radius = min(self.width() * 0.37, (self.height() - 46) * 0.46)
            self._avatar.paint(
                p, self.width() / 2, 127, radius,
                qcol(C.PRI), qcol(C.ACC), QColor(4, 10, 18, 255),
            )
        else:
            p.setPen(QColor(255, 180, 80))
            p.drawText(self.rect().adjusted(10, 45, -10, -10),
                       Qt.AlignmentFlag.AlignCenter, "Face renderer unavailable")
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self._close_button.geometry().contains(event.position().toPoint()):
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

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

    def show_near_corner(self):
        screen = QApplication.screenAt(self.cursor().pos()) or QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.move(area.right() - self.width() - 20, area.bottom() - self.height() - 20)
        self.show()
        self.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.visibility_changed.emit(False)

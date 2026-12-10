"""Transparent floating hologram.

The window is frameless, always-on-top, and uses ``WA_TranslucentBackground``;
nothing paints an opaque background, so there is no square, card, or panel
behind the centrepiece. It renders whichever centrepiece the HUD currently
uses, follows HUD style/expression/status changes while open, and keeps
drag / resize / position behaviour. Geometry is persisted with QSettings.
"""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint, QSettings, Qt, QTimer
from PyQt6.QtWidgets import QBoxLayout, QWidget

from .centrepiece import create_centrepiece

GRIP = 22.0
DEFAULT_SIZE = 320
SETTINGS_ORG = "Adesuwa"
SETTINGS_APP = "Adesuwa"


class FloatingHologram(QWidget):
    def __init__(self, centrepiece: str = "face", theme: str = "dark", parent: QWidget | None = None):
        super().__init__(parent)
        self._kind = centrepiece
        self._theme = theme
        self._expression = "neutral"
        self._status = "idle"
        self._dragging = False
        self._resizing = False
        self._drag_offset = QPoint()
        self._resize_start_size = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setWindowTitle("Adesuwa")

        layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._centrepiece = create_centrepiece(self._kind, self)
        self._centrepiece.set_palette_name(self._theme)
        layout.addWidget(self._centrepiece)

        self._install_filters(self)
        self._install_filters(self._centrepiece)
        self._restore_geometry()
        if self._kind != centrepiece:
            # Settings remembered a different centrepiece than the default.
            self.set_centrepiece(self._kind)
        if not self.size().isValid() or self.size().isEmpty():
            self.resize(DEFAULT_SIZE, DEFAULT_SIZE)

    # -- style follow ------------------------------------------------------
    def apply_style(self, centrepiece: str, theme: str, expression: str, status: str) -> None:
        self._expression = expression
        self._status = status
        self.set_theme(theme)
        self.set_centrepiece(centrepiece)
        self._centrepiece.set_expression(expression)
        self._centrepiece.set_status(status)

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        if hasattr(self, "_centrepiece"):
            self._centrepiece.set_palette_name(theme)
        self._save_settings()

    def set_centrepiece(self, kind: str) -> None:
        if kind == self._kind and self._centrepiece is not None:
            return
        parent_layout = self.layout()
        if self._centrepiece is not None:
            parent_layout.removeWidget(self._centrepiece)
            self._centrepiece.deleteLater()
        self._kind = kind
        self._centrepiece = create_centrepiece(kind, self)
        self._centrepiece.set_palette_name(self._theme)
        self._centrepiece.set_expression(self._expression)
        self._centrepiece.set_status(self._status)
        self._install_filters(self._centrepiece)
        parent_layout.addWidget(self._centrepiece)
        self._save_settings()

    # -- forwarded state ---------------------------------------------------
    def set_speaking(self, speaking: bool) -> None:
        self._centrepiece.set_speaking(speaking)

    def set_listening(self, listening: bool) -> None:
        self._centrepiece.set_listening(listening)

    def set_level(self, level: float) -> None:
        self._centrepiece.set_level(level)

    def set_expression(self, expression: str) -> None:
        self._expression = expression
        self._centrepiece.set_expression(expression)

    def set_status(self, status: str) -> None:
        self._status = status
        self._centrepiece.set_status(status)

    # -- painting: intentionally nothing ----------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        # Deliberately empty: no background, no card, no square.
        pass

    # -- drag / resize -----------------------------------------------------
    def _install_filters(self, obj: QObject) -> None:
        obj.installEventFilter(self)
        obj.setMouseTracking(True)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.MouseButtonPress:
            me = event  # runtime object is a QMouseEvent
            if me.button() == Qt.MouseButton.LeftButton:
                if self._in_grip(me.position().toPoint()):
                    self._resizing = True
                    self._resize_start_size = self.size()
                    self._drag_offset = me.globalPosition().toPoint()
                else:
                    self._dragging = True
                    self._drag_offset = me.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
        elif event.type() == QEvent.Type.MouseMove:
            me = event
            if self._dragging:
                self.move(me.globalPosition().toPoint() - self._drag_offset)
                return True
            if self._resizing and self._resize_start_size is not None:
                delta = me.globalPosition().toPoint() - self._drag_offset
                new_w = max(120, self._resize_start_size.width() + delta.x())
                new_h = max(120, self._resize_start_size.height() + delta.y())
                self.resize(int(new_w), int(new_h))
                return True
        elif event.type() == QEvent.Type.MouseButtonRelease:
            if self._dragging or self._resizing:
                self._dragging = False
                self._resizing = False
                self._save_settings()
                return True
        elif event.type() == QEvent.Type.MouseButtonDblClick:
            self.resize(DEFAULT_SIZE, DEFAULT_SIZE)
            self._save_settings()
            return True
        return super().eventFilter(obj, event)

    def _in_grip(self, pos: QPoint) -> bool:
        return pos.x() >= self.width() - GRIP and pos.y() >= self.height() - GRIP

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._save_settings)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        QTimer.singleShot(0, self._save_settings)

    # -- persistence -------------------------------------------------------
    def _settings(self) -> QSettings:
        return QSettings(SETTINGS_ORG, SETTINGS_APP)

    def _save_settings(self) -> None:
        s = self._settings()
        s.setValue("floating/visible", True)
        s.setValue("floating/kind", self._kind)
        s.setValue("floating/theme", self._theme)
        s.setValue("floating/geometry", self.saveGeometry())
        s.sync()

    def _restore_geometry(self) -> None:
        s = self._settings()
        kind = s.value("floating/kind", self._kind)
        theme = s.value("floating/theme", self._theme)
        self._kind = str(kind)
        self._theme = str(theme)
        geo = s.value("floating/geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._save_settings()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._save_settings()
        super().closeEvent(event)

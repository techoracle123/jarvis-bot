"""Interactive Qt view for the lightweight SVG market chart."""
from __future__ import annotations

from datetime import datetime, timezone
import re

from PyQt6.QtCore import QByteArray, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtSvgWidgets import QGraphicsSvgItem
from PyQt6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView


_ATTR = re.compile(r'\b(data-[a-z-]+)="([^"]*)"')


class InteractiveMarketChart(QGraphicsView):
    """Zoom with the wheel, pan by dragging, inspect price/time via crosshair.

    Live SVG replacements keep the current zoom and pan so an incoming tick
    never yanks the chart away from the region the user is inspecting.
    """
    coordinatesChanged = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor("#07101d"))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumHeight(430)
        self.setMouseTracking(True)
        self._renderer = None
        self._item = None
        self._vertical = None
        self._horizontal = None
        self._bounds: dict[str, float] = {}
        self._has_fit = False
        self._pending_initial_fit = True

    def set_svg(self, svg: str) -> None:
        attrs = dict(_ATTR.findall(str(svg).split(">", 1)[0]))
        values = {}
        for key in ("data-price-min", "data-price-max", "data-time-start", "data-time-end",
                    "data-plot-left", "data-plot-right", "data-plot-top", "data-plot-bottom"):
            try:
                values[key] = float(attrs[key])
            except (KeyError, TypeError, ValueError):
                pass
        old_rect = self._scene.sceneRect()
        keep_view = self._item is not None and self._has_fit
        transform = self.transform()
        center = self.mapToScene(self.viewport().rect().center()) if keep_view else None
        self._scene.clear()
        self._renderer = QSvgRenderer(QByteArray(str(svg).encode("utf-8")))
        if not self._renderer.isValid():
            raise ValueError("Invalid market chart SVG")
        item = QGraphicsSvgItem()
        item.setSharedRenderer(self._renderer)
        item.setZValue(0)
        self._scene.addItem(item)
        self._item = item
        bounds = item.boundingRect()
        self._scene.setSceneRect(bounds)
        self._bounds = values
        pen = QPen(QColor("#d5e6f5"), 1, Qt.PenStyle.DashLine)
        self._vertical = self._scene.addLine(0, 0, 0, 0, pen)
        self._horizontal = self._scene.addLine(0, 0, 0, 0, pen)
        self._vertical.setZValue(5)
        self._horizontal.setZValue(5)
        self._vertical.setVisible(False)
        self._horizontal.setVisible(False)
        if keep_view:
            self.setTransform(transform)
            if center is not None:
                self.centerOn(center)
        else:
            self.fitInView(bounds, Qt.AspectRatioMode.KeepAspectRatio)
            self._has_fit = True
            if self.isVisible():
                self._pending_initial_fit = False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._pending_initial_fit and self._item is not None:
            self._pending_initial_fit = False
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(0, self.reset_view)

    def reset_view(self) -> None:
        if self._item is not None:
            self.fitInView(self._item.boundingRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self._has_fit = True

    def wheelEvent(self, event) -> None:
        current = self.transform().m11()
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        if 0.45 <= current * factor <= 8.0:
            self.scale(factor, factor)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        point = self.mapToScene(event.position().toPoint())
        if not self._bounds:
            return
        left = self._bounds.get("data-plot-left", 76.0)
        right = self._bounds.get("data-plot-right", 1016.0)
        top = self._bounds.get("data-plot-top", 96.0)
        bottom = self._bounds.get("data-plot-bottom", 502.0)
        if not (left <= point.x() <= right and top <= point.y() <= bottom):
            self._vertical.setVisible(False)
            self._horizontal.setVisible(False)
            self.coordinatesChanged.emit("Scroll to zoom · drag to pan · double-click to reset")
            return
        self._vertical.setLine(point.x(), top, point.x(), bottom)
        self._horizontal.setLine(left, point.y(), right, point.y())
        self._vertical.setVisible(True)
        self._horizontal.setVisible(True)
        price_min = self._bounds.get("data-price-min")
        price_max = self._bounds.get("data-price-max")
        start = self._bounds.get("data-time-start")
        end = self._bounds.get("data-time-end")
        price = "price n/a"
        timestamp = "time n/a"
        if price_min is not None and price_max is not None:
            value = price_max - ((point.y() - top) / max(bottom - top, 1.0)) * (price_max - price_min)
            price = f"{value:.6f}"
        if start is not None and end is not None:
            epoch = start + ((point.x() - left) / max(right - left, 1.0)) * (end - start)
            timestamp = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        self.coordinatesChanged.emit(f"{price} · {timestamp} · wheel zoom / drag pan / double-click reset")

    def leaveEvent(self, event) -> None:
        if self._vertical is not None:
            self._vertical.setVisible(False)
            self._horizontal.setVisible(False)
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.reset_view()
        event.accept()

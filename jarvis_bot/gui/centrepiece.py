"""Animated HUD centrepieces: face, arc reactor, and deck core.

Each renderer is a QWidget that paints itself with QPainter and runs its own
animation timer. Expressions and status are plain setters so both the main HUD
and the floating hologram can drive the same object kind.
"""

from __future__ import annotations

import math

from PyQt6.QtCore import Qt, QTimer, QSize
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from .theme import Palette, get_palette

EXPRESSIONS = ("neutral", "happy", "listening", "speaking", "thinking", "concerned")


class CentrepieceBase(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette: Palette = get_palette("dark")
        self._expression = "neutral"
        self._status = "idle"
        self._speaking = False
        self._listening = False
        self._level = 0.0
        self._t = 0.0
        self._mouth = 0.0
        self._blink = 0.0
        self._next_blink = 2.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        self._timer.start()
        self.setAutoFillBackground(False)

    # -- public API --------------------------------------------------------
    def set_palette_name(self, name: str) -> None:
        self._palette = get_palette(name)
        self.update()

    def set_expression(self, expression: str) -> None:
        expr = expression.lower()
        if expr not in EXPRESSIONS:
            expr = "neutral"
        self._expression = expr
        self.update()

    def set_status(self, status: str) -> None:
        self._status = status
        self.update()

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = bool(speaking)
        self.update()

    def set_listening(self, listening: bool) -> None:
        self._listening = bool(listening)
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))
        self.update()

    def expression(self) -> str:
        return self._expression

    # -- animation ---------------------------------------------------------
    def _advance(self) -> None:
        self._t += 0.033
        # Smooth mouth toward target.
        target = 1.0 if self._speaking else 0.0
        self._mouth += (target - self._mouth) * 0.25
        # Blink scheduling.
        self._next_blink -= 0.033
        if self._next_blink <= 0:
            self._blink = 1.0
            self._next_blink = 2.2 + (math.sin(self._t * 1.7) + 1.0) * 1.6
        if self._blink > 0:
            self._blink = max(0.0, self._blink - 0.18)
        if self.isVisible():
            self.update()

    def _pen(self, color: QColor, width: float) -> QPen:
        pen = QPen(color)
        pen.setWidthF(width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def _glow(self, painter: QPainter, rect, color: QColor, radius: float) -> None:
        grad = QRadialGradient(rect.center(), radius)
        grad.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), 90))
        grad.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        painter.setBrush(QBrush(grad))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(rect)


class FaceRenderer(CentrepieceBase):
    """Female-presenting animated face with blink, gaze, and expressions."""

    def sizeHint(self):
        return QSize(320, 320)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self._palette
        w, h = self.width(), self.height()
        s = min(w, h)
        cx, cy = w / 2.0, h / 2.0
        painter.translate(cx, cy)
        scale = s / 320.0

        # Ambient glow behind the head.
        glow_rect = painter.viewport()
        self._glow(painter, glow_rect, pal.qcolor("accent"), s * 0.55)

        # Breathing / speaking bob.
        bob = math.sin(self._t * 1.6) * 2.0 * scale
        painter.translate(0.0, bob)

        self._draw_hair(painter, scale, pal)
        self._draw_shoulders(painter, scale, pal)
        self._draw_head(painter, scale, pal)
        self._draw_ears(painter, scale, pal)
        self._draw_brows(painter, scale, pal)
        self._draw_eyes(painter, scale, pal)
        self._draw_nose(painter, scale, pal)
        self._draw_mouth(painter, scale, pal)
        self._draw_blush(painter, scale, pal)
        self._draw_hud_ring(painter, scale, pal)

    def _draw_hair(self, p: QPainter, k: float, pal: Palette) -> None:
        hair = pal.qcolor("hair")
        path = QPainterPath()
        # Long hair behind the head and shoulders.
        path.moveTo(-0.34 * 320 * k, 0.34 * 320 * k)
        path.cubicTo(-0.42 * 320 * k, -0.05 * 320 * k, -0.28 * 320 * k, -0.42 * 320 * k, 0.0, -0.40 * 320 * k)
        path.cubicTo(0.28 * 320 * k, -0.42 * 320 * k, 0.42 * 320 * k, -0.05 * 320 * k, 0.34 * 320 * k, 0.34 * 320 * k)
        path.cubicTo(0.30 * 320 * k, 0.42 * 320 * k, 0.22 * 320 * k, 0.46 * 320 * k, 0.18 * 320 * k, 0.44 * 320 * k)
        path.lineTo(-0.18 * 320 * k, 0.44 * 320 * k)
        path.cubicTo(-0.22 * 320 * k, 0.46 * 320 * k, -0.30 * 320 * k, 0.42 * 320 * k, -0.34 * 320 * k, 0.34 * 320 * k)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(hair))
        p.drawPath(path)
        # Hair sheen.
        sheen = QLinearGradient(-0.3 * 320 * k, -0.4 * 320 * k, 0.3 * 320 * k, 0.2 * 320 * k)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 26))
        sheen.setColorAt(0.5, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(sheen))
        p.drawPath(path)

    def _draw_shoulders(self, p: QPainter, k: float, pal: Palette) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(pal.panel)))
        path = QPainterPath()
        path.addRoundedRect(-0.28 * 320 * k, 0.30 * 320 * k, 0.56 * 320 * k, 0.20 * 320 * k, 18 * k, 14 * k)
        p.drawPath(path)
        p.setPen(self._pen(pal.qcolor("accent"), 1.2 * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(-0.28 * 320 * k, 0.30 * 320 * k, 0.56 * 320 * k, 0.20 * 320 * k, 18 * k, 14 * k)

    def _draw_head(self, p: QPainter, k: float, pal: Palette) -> None:
        rect = QtCore_rect(-0.24 * 320 * k, -0.34 * 320 * k, 0.48 * 320 * k, 0.66 * 320 * k)
        grad = QRadialGradient(rect.center(), rect.width() * 0.8)
        grad.setColorAt(0.0, QColor(255, 226, 196))
        grad.setColorAt(1.0, QColor(pal.skin))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(rect)
        # HUD contour.
        p.setPen(self._pen(QColor(pal.accent.red(), pal.accent.green(), pal.accent.blue(), 110), 1.0 * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

    def _draw_ears(self, p: QPainter, k: float, pal: Palette) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(pal.skin)))
        p.drawEllipse(QtCore_rect(-0.27 * 320 * k, -0.02 * 320 * k, 0.05 * 320 * k, 0.08 * 320 * k))
        p.drawEllipse(QtCore_rect(0.22 * 320 * k, -0.02 * 320 * k, 0.05 * 320 * k, 0.08 * 320 * k))

    def _draw_brows(self, p: QPainter, k: float, pal: Palette) -> None:
        expr = self._expression
        raise_amt = {"happy": 6, "surprised": 8, "thinking": 3, "concerned": 2, "listening": 5, "speaking": 4}.get(expr, 4)
        tilt = {"concerned": -5, "thinking": 2}.get(expr, 0)
        p.setPen(self._pen(QColor(pal.hair), 3.2 * k))
        for sign in (-1, 1):
            y = (-0.13 + raise_amt * 0.004) * 320 * k
            x = sign * 0.11 * 320 * k
            path = QPainterPath()
            path.moveTo(x - sign * 0.07 * 320 * k, y + tilt * k)
            path.quadTo(x, y - 0.035 * 320 * k, x + sign * 0.07 * 320 * k, y + tilt * 0.6 * k)
            p.drawPath(path)

    def _draw_eyes(self, p: QPainter, k: float, pal: Palette) -> None:
        expr = self._expression
        openness = {"happy": 0.85, "concerned": 0.8, "thinking": 0.7, "listening": 1.0, "speaking": 0.9}.get(expr, 0.9)
        gaze_x = 0.0
        gaze_y = {"thinking": -0.25, "listening": 0.0, "concerned": 0.1}.get(expr, 0.0)
        for sign in (-1, 1):
            cx = sign * 0.115 * 320 * k
            cy = -0.055 * 320 * k
            rx, ry = 0.062 * 320 * k, 0.040 * 320 * k * openness
            white = QtCore_rect(cx - rx, cy - ry, rx * 2, ry * 2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(250, 250, 250)))
            p.drawEllipse(white)
            # Iris and pupil clipped to the eye.
            p.save()
            p.setClipRect(white)
            iris_r = 0.028 * 320 * k
            ix = cx + gaze_x * 0.02 * 320 * k
            iy = cy + gaze_y * 0.02 * 320 * k
            p.setBrush(QBrush(QColor(pal.eye)))
            p.drawEllipse(QtCore_rect(ix - iris_r, iy - iris_r, iris_r * 2, iris_r * 2))
            p.setBrush(QBrush(QColor(18, 18, 22)))
            pr = 0.012 * 320 * k
            p.drawEllipse(QtCore_rect(ix - pr, iy - pr, pr * 2, pr * 2))
            p.setBrush(QBrush(QColor(255, 255, 255, 220)))
            hr = 0.006 * 320 * k
            p.drawEllipse(QtCore_rect(ix - hr * 1.4, iy - hr * 1.6, hr * 2, hr * 2))
            p.restore()
            # Upper lid line.
            p.setPen(self._pen(QColor(pal.hair), 1.6 * k))
            p.setBrush(Qt.BrushStyle.NoBrush)
            lid = QPainterPath()
            lid.moveTo(cx - rx, cy)
            lid.quadTo(cx, cy - ry * 1.5, cx + rx, cy)
            p.drawPath(lid)
            # Blink lid.
            if self._blink > 0:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor(pal.skin)))
                p.save()
                p.setClipRect(white)
                p.drawRect(QtCore_rect(white.left(), white.top(), white.width(), white.height() * self._blink))
                p.restore()

    def _draw_nose(self, p: QPainter, k: float, pal: Palette) -> None:
        p.setPen(self._pen(QColor(150, 96, 70), 1.4 * k))
        path = QPainterPath()
        path.moveTo(0.0, 0.02 * 320 * k)
        path.quadTo(0.018 * 320 * k, 0.075 * 320 * k, -0.012 * 320 * k, 0.09 * 320 * k)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _draw_mouth(self, p: QPainter, k: float, pal: Palette) -> None:
        expr = self._expression
        smile = {"happy": 1.0, "speaking": 0.2, "listening": 0.35, "neutral": 0.3, "thinking": 0.1, "concerned": -0.4}.get(expr, 0.3)
        speak = self._mouth * (0.55 + 0.45 * abs(math.sin(self._t * 11.0)))
        width = 0.115 * 320 * k
        cy = 0.185 * 320 * k
        open_h = (0.012 + 0.055 * speak) * 320 * k
        lip = QColor(pal.lip)
        # Lower lip.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(lip))
        lower = QPainterPath()
        lower.moveTo(-width, cy)
        lower.quadTo(0.0, cy + 0.030 * 320 * k * (1 + smile) + open_h, width, cy)
        lower.quadTo(0.0, cy + 0.055 * 320 * k + open_h, -width, cy)
        p.drawPath(lower)
        # Mouth opening.
        if speak > 0.02:
            p.setBrush(QBrush(QColor(84, 28, 38)))
            opening = QPainterPath()
            opening.moveTo(-width * 0.82, cy)
            opening.quadTo(0.0, cy + open_h * 0.6, width * 0.82, cy)
            opening.quadTo(0.0, cy + open_h * 1.25, -width * 0.82, cy)
            p.drawPath(opening)
        # Upper lip line.
        p.setPen(self._pen(QColor(120, 52, 66), 1.2 * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        upper = QPainterPath()
        upper.moveTo(-width, cy)
        upper.quadTo(0.0, cy - 0.012 * 320 * k + smile * 0.012 * 320 * k, width, cy)
        p.drawPath(upper)

    def _draw_blush(self, p: QPainter, k: float, pal: Palette) -> None:
        if self._expression not in ("happy", "speaking"):
            return
        p.setPen(Qt.PenStyle.NoPen)
        for sign in (-1, 1):
            grad = QRadialGradient(
                sign * 0.16 * 320 * k, 0.10 * 320 * k, 0.05 * 320 * k
            )
            grad.setColorAt(0.0, QColor(255, 130, 150, 70))
            grad.setColorAt(1.0, QColor(255, 130, 150, 0))
            p.setBrush(QBrush(grad))
            p.drawEllipse(QtCore_rect(sign * 0.16 * 320 * k - 0.05 * 320 * k, 0.10 * 320 * k - 0.03 * 320 * k, 0.10 * 320 * k, 0.06 * 320 * k))

    def _draw_hud_ring(self, p: QPainter, k: float, pal: Palette) -> None:
        accent = pal.qcolor("accent")
        rect = QtCore_rect(-0.29 * 320 * k, -0.39 * 320 * k, 0.58 * 320 * k, 0.78 * 320 * k)
        p.setPen(self._pen(QColor(accent.red(), accent.green(), accent.blue(), 70), 1.0 * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)
        # Audio-reactive arc.
        span = 60 + 300 * self._level
        p.setPen(self._pen(accent, 2.4 * k))
        p.drawArc(rect, 90 * 16, -int(span * 16))


class ArcReactorRenderer(CentrepieceBase):
    """Glowing concentric arc reactor with rotating segments."""

    def sizeHint(self):
        return QSize(320, 320)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self._palette
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        R = min(w, h) * 0.42
        accent = pal.qcolor("accent")
        pulse = 0.75 + 0.25 * math.sin(self._t * 3.0)
        self._glow(painter, painter.viewport(), accent, R * 1.4)

        painter.translate(cx, cy)
        # Outer housing.
        painter.setPen(self._pen(QColor(40, 48, 60), 3))
        painter.setBrush(QBrush(QColor(12, 18, 26)))
        painter.drawEllipse(QtCore_rect(-R, -R, 2 * R, 2 * R))
        # Ticks.
        painter.setPen(self._pen(QColor(accent.red(), accent.green(), accent.blue(), 120), 2))
        for i in range(24):
            a = math.radians(i * 15 + self._t * 8)
            r1, r2 = R * 0.92, R * 0.98
            painter.drawLine(int(r1 * math.cos(a)), int(r1 * math.sin(a)), int(r2 * math.cos(a)), int(r2 * math.sin(a)))
        # Rotating segmented rings.
        for ring, (radius, segments, speed, alpha) in enumerate(
            ((0.80, 10, 1.0, 170), (0.64, 8, -1.6, 200), (0.48, 6, 2.4, 220))
        ):
            r = R * radius
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), alpha))
            gap = math.radians(6)
            for i in range(segments):
                start = self._t * speed + i * (2 * math.pi / segments)
                span = (2 * math.pi / segments) - gap
                path = QPainterPath()
                path.arcMoveTo(QtCore_rect(-r, -r, 2 * r, 2 * r), -math.degrees(start))
                path.arcTo(QtCore_rect(-r, -r, 2 * r, 2 * r), -math.degrees(start), -math.degrees(span))
                painter.drawPath(path)
        # Core.
        core_r = R * (0.20 + 0.02 * pulse + 0.05 * self._level)
        grad = QRadialGradient(0, 0, core_r)
        grad.setColorAt(0.0, QColor(255, 255, 255))
        grad.setColorAt(0.35, accent)
        grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QtCore_rect(-core_r, -core_r, 2 * core_r, 2 * core_r))
        # Status ring.
        painter.setPen(self._pen(QColor(accent.red(), accent.green(), accent.blue(), 90), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QtCore_rect(-R * 0.88, -R * 0.88, 2 * R * 0.88, 2 * R * 0.88))


class DeckCoreRenderer(CentrepieceBase):
    """Hexagonal deck core with rotating spokes and status lights."""

    def sizeHint(self):
        return QSize(320, 320)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self._palette
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        R = min(w, h) * 0.42
        accent = pal.qcolor("accent")
        self._glow(painter, painter.viewport(), accent, R * 1.3)
        painter.translate(cx, cy)

        # Deck grid.
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 24), 1))
        for i in range(-4, 5):
            off = i * R * 0.22
            painter.drawLine(int(off), int(-R), int(off), int(R))
            painter.drawLine(int(-R), int(off), int(R), int(off))

        # Outer hex.
        self._hex(painter, R, QColor(20, 28, 38), self._pen(QColor(accent.red(), accent.green(), accent.blue(), 120), 2))
        # Rotating hex segments.
        for ring, (radius, speed, alpha) in enumerate(((0.82, 0.6, 90), (0.55, -1.1, 140), (0.30, 1.8, 190))):
            r = R * radius
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), alpha))
            rot = self._t * speed
            for i in range(6):
                a = rot + i * math.pi / 3
                x, y = r * math.cos(a), r * math.sin(a)
                painter.drawEllipse(QtCore_rect(x - R * 0.035, y - R * 0.035, R * 0.07, R * 0.07))
        # Core hex.
        self._hex(painter, R * 0.20, accent, self._pen(QColor(255, 255, 255, 200), 1.5))
        # Status lights.
        colors = [pal.qcolor("ok"), pal.qcolor("warn"), pal.qcolor("danger")]
        for i, color in enumerate(colors):
            on = (int(self._t * 2) + i) % 3 == 0
            painter.setBrush(QBrush(color if on else QColor(color.red(), color.green(), color.blue(), 50)))
            painter.setPen(Qt.PenStyle.NoPen)
            a = -math.pi / 2 + i * (2 * math.pi / 3)
            x, y = R * 0.72 * math.cos(a), R * 0.72 * math.sin(a)
            painter.drawEllipse(QtCore_rect(x - 4, y - 4, 8, 8))

    def _hex(self, p: QPainter, r: float, fill: QColor, pen: QPen) -> None:
        path = QPainterPath()
        for i in range(6):
            a = math.pi / 6 + i * math.pi / 3
            x, y = r * math.cos(a), r * math.sin(a)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        path.closeSubpath()
        p.setPen(pen)
        p.setBrush(QBrush(fill))
        p.drawPath(path)


def QtCore_rect(x: float, y: float, w: float, h: float):
    """Local helper to avoid importing QRectF at module import in tests."""
    from PyQt6.QtCore import QRectF

    return QRectF(x, y, w, h)


CENTREPIECES = {
    "face": FaceRenderer,
    "arc_reactor": ArcReactorRenderer,
    "deck_core": DeckCoreRenderer,
}


def create_centrepiece(kind: str, parent: QWidget | None = None) -> CentrepieceBase:
    cls = CENTREPIECES.get(kind, FaceRenderer)
    return cls(parent)

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from capture import ScreenCapture, compute_bounding_box


@dataclass
class _Sparkle:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    radius: float
    color: QColor


_PALETTE = [
    QColor("#60A5FA"),  # Sky
    QColor("#818CF8"),  # Indigo
    QColor("#C084FC"),  # Violet
    QColor("#38BDF8"),  # Cyan
    QColor("#F472B6"),  # Rose accent
]


def _smooth_path(points: list[QPointF]) -> QPainterPath:
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(points[0])
    if len(points) == 1:
        return path
    if len(points) == 2:
        path.lineTo(points[1])
        return path
    for i in range(1, len(points) - 1):
        mid = QPointF(
            (points[i].x() + points[i + 1].x()) * 0.5,
            (points[i].y() + points[i + 1].y()) * 0.5,
        )
        path.quadTo(points[i], mid)
    path.lineTo(points[-1])
    return path


class CircleOverlay(QWidget):
    """Frameless multi-monitor frozen overlay with glowing circle/lasso + Shift-box drag."""

    selection_completed = Signal(object, object)  # (QRectF local_rect, QPoint global_anchor)
    cancelled = Signal()

    def __init__(self, capture: ScreenCapture, default_mode: str = "circle", show_hint: bool = True) -> None:
        super().__init__(None)
        self._capture = capture
        self._default_mode = default_mode if default_mode in ("circle", "box") else "circle"
        self._show_hint = show_hint

        self._drawing = False
        self._using_box = self._default_mode == "box"
        self._shift_down = False
        self._points: list[QPointF] = []
        self._box_start: QPointF | None = None
        self._box_end: QPointF | None = None

        self._phase = 0.0
        self._sparkles: list[_Sparkle] = []
        self._releasing = False
        self._release_progress = 0.0
        self._final_rect: QRectF | None = None

        self._hint_message = ""
        self._hint_flash_ticks = 0

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(capture.virtual_rect)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)  # ~60fps smooth trail & sparkles

    def show_and_grab(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _effective_box_mode(self) -> bool:
        return (self._default_mode == "box") ^ self._shift_down

    def _tick(self) -> None:
        self._phase = (self._phase + 0.065) % (math.tau)

        # Update sparkles
        alive: list[_Sparkle] = []
        for s in self._sparkles:
            s.x += s.vx
            s.y += s.vy
            s.vx *= 0.94
            s.vy *= 0.94
            s.life -= 0.032
            if s.life > 0:
                alive.append(s)
        self._sparkles = alive

        if self._hint_flash_ticks > 0:
            self._hint_flash_ticks -= 1
            if self._hint_flash_ticks == 0:
                self._hint_message = ""

        if self._releasing:
            self._release_progress = min(1.0, self._release_progress + 0.095)
            if self._release_progress >= 1.0:
                self._timer.stop()
                rect = self._final_rect
                self.close()
                if rect is not None:
                    global_anchor = self.mapToGlobal(rect.bottomRight().toPoint())
                    self.selection_completed.emit(rect, global_anchor)
                return

        self.update()

    def _spawn_sparkles(self, pt: QPointF, count: int = 2) -> None:
        for _ in range(count):
            angle = random.uniform(0, math.tau)
            speed = random.uniform(0.35, 1.8)
            color = random.choice(_PALETTE)
            self._sparkles.append(
                _Sparkle(
                    x=pt.x() + random.uniform(-4, 4),
                    y=pt.y() + random.uniform(-4, 4),
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed,
                    life=1.0,
                    max_life=1.0,
                    radius=random.uniform(1.6, 3.6),
                    color=color,
                )
            )

    def _current_selection_rect(self) -> QRectF | None:
        if self._using_box:
            if self._box_start is None or self._box_end is None:
                return None
            return QRectF(self._box_start, self._box_end).normalized()
        if len(self._points) >= 2:
            return compute_bounding_box(self._points, float(self.width()), float(self.height()), padding=6.0)
        return None

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
            return
        if event.key() == Qt.Key.Key_Shift:
            self._shift_down = True
            if not self._drawing:
                self._using_box = self._effective_box_mode()
            self.update()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Shift:
            self._shift_down = False
            if not self._drawing:
                self._using_box = self._effective_box_mode()
            self.update()
            return
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._releasing:
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        self._shift_down = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._using_box = self._effective_box_mode()
        self._drawing = True
        pt = event.position()

        if self._using_box:
            self._box_start = pt
            self._box_end = pt
            self._points.clear()
        else:
            self._points = [pt]
            self._box_start = None
            self._box_end = None
        self._spawn_sparkles(pt, count=4)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._releasing:
            return
        self._shift_down = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not self._drawing:
            self._using_box = self._effective_box_mode()
            self.update()
            return

        pt = event.position()
        if self._using_box:
            self._box_end = pt
            self._spawn_sparkles(pt, count=1)
        else:
            if not self._points or math.hypot(pt.x() - self._points[-1].x(), pt.y() - self._points[-1].y()) >= 3.0:
                self._points.append(pt)
                self._spawn_sparkles(pt, count=2)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._releasing or not self._drawing or event.button() != Qt.MouseButton.LeftButton:
            return
        self._drawing = False

        if self._using_box and self._box_start is not None and self._box_end is not None:
            raw = QRectF(self._box_start, self._box_end).normalized()
            rect = raw.intersected(QRectF(0, 0, float(self.width()), float(self.height())))
            if rect.width() < 16 or rect.height() < 16:
                rect = None
        else:
            rect = compute_bounding_box(
                self._points, float(self.width()), float(self.height()), padding=10.0
            )

        if rect is None:
            self._points.clear()
            self._box_start = None
            self._box_end = None
            self._hint_message = "Draw a slightly larger circle or box"
            self._hint_flash_ticks = 95
            self.update()
            return

        self._final_rect = rect
        self._releasing = True
        self._release_progress = 0.0

        # Burst of sparkles around release rectangle corners
        for corner in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
            self._spawn_sparkles(corner, count=5)
        self.update()

    def _cancel(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self.close()
        self.cancelled.emit()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        target_rect = QRectF(0, 0, float(self.width()), float(self.height()))
        # Draw frozen desktop screenshot
        painter.drawImage(target_rect, self._capture.qimage)

        # Dimmed ambient scrim with subtle luminous edge vignette
        dim_path = QPainterPath()
        dim_path.addRect(target_rect)

        active_rect = self._final_rect if self._releasing else self._current_selection_rect()
        cutout_path: QPainterPath | None = None

        if active_rect is not None:
            cutout_path = QPainterPath()
            if self._using_box or self._releasing:
                cutout_path.addRoundedRect(active_rect, 14, 14)
            elif len(self._points) >= 4:
                closed = _smooth_path(self._points)
                closed.closeSubpath()
                cutout_path = closed
            else:
                cutout_path.addRoundedRect(active_rect, 14, 14)
            dim_path = dim_path.subtracted(cutout_path)

        painter.fillPath(dim_path, QColor(0, 0, 0, 132))

        # Subtle prismatic screen-border halo (very soft, Android Circle to Search cue)
        edge_alpha = 70 + int(22 * math.sin(self._phase))
        border_grad = QLinearGradient(0, 0, target_rect.width(), target_rect.height())
        shift = (math.sin(self._phase * 0.8) + 1.0) * 0.5
        c1 = QColor(96, 165, 250, edge_alpha)
        c2 = QColor(192, 132, 252, edge_alpha)
        c3 = QColor(56, 189, 248, edge_alpha)
        border_grad.setColorAt(0.0, c1 if shift < 0.5 else c2)
        border_grad.setColorAt(0.5, c3)
        border_grad.setColorAt(1.0, c2 if shift < 0.5 else c1)
        painter.setPen(QPen(border_grad, 6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(target_rect.adjusted(3, 3, -3, -3))

        # Draw active selection halo
        if self._releasing and self._final_rect is not None:
            self._paint_release_halo(painter, self._final_rect)
        elif self._using_box and self._box_start is not None and self._box_end is not None:
            self._paint_box_selection(painter, QRectF(self._box_start, self._box_end).normalized())
        elif len(self._points) >= 2:
            self._paint_freehand_halo(painter, self._points)

        # Draw floating shimmer sparkles
        for s in self._sparkles:
            alpha = max(0, min(255, int(255 * s.life)))
            r = s.radius * (0.4 + 0.6 * s.life)
            grad = QRadialGradient(QPointF(s.x, s.y), r * 2.2)
            col = QColor(s.color.red(), s.color.green(), s.color.blue(), alpha)
            col_fade = QColor(s.color.red(), s.color.green(), s.color.blue(), 0)
            grad.setColorAt(0.0, QColor(255, 255, 255, alpha))
            grad.setColorAt(0.35, col)
            grad.setColorAt(1.0, col_fade)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawEllipse(QPointF(s.x, s.y), r * 2.2, r * 2.2)

        # Top-center sleek pill HUD
        if self._show_hint or self._hint_message:
            self._paint_hint_pill(painter)

    def _animated_conical_brush(self, center: QPointF, alpha: int = 255) -> QConicalGradient:
        deg = math.degrees(self._phase) * 2.2
        grad = QConicalGradient(center, deg)
        stops = [
            (0.00, "#60A5FA"),
            (0.22, "#818CF8"),
            (0.46, "#C084FC"),
            (0.68, "#F472B6"),
            (0.84, "#38BDF8"),
            (1.00, "#60A5FA"),
        ]
        for pos, hex_c in stops:
            c = QColor(hex_c)
            c.setAlpha(alpha)
            grad.setColorAt(pos, c)
        return grad

    def _paint_freehand_halo(self, painter: QPainter, points: list[QPointF]) -> None:
        path = _smooth_path(points)
        rect = path.boundingRect()
        center = rect.center()

        # Soft outer bloom layers
        for width, alpha in ((22, 46), (12, 95), (6, 210)):
            pen = QPen(self._animated_conical_brush(center, alpha), width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        # Crisp luminous white core trail
        core = QPen(QColor(255, 255, 255, 235), 2.4)
        core.setCapStyle(Qt.PenCapStyle.RoundCap)
        core.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(core)
        painter.drawPath(path)

    def _paint_box_selection(self, painter: QPainter, rect: QRectF) -> None:
        if rect.width() < 2 or rect.height() < 2:
            return
        center = rect.center()
        for width, alpha in ((18, 42), (9, 95), (3.5, 225)):
            pen = QPen(self._animated_conical_brush(center, alpha), width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 14, 14)

        core = QPen(QColor(255, 255, 255, 230), 1.8)
        painter.setPen(core)
        painter.drawRoundedRect(rect, 14, 14)

        # Subtle dimension badge underneath the box
        label = f"{int(rect.width() * self._capture.scale_x)} × {int(rect.height() * self._capture.scale_y)}"
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(label) + 16
        th = 22
        bx = max(8.0, min(self.width() - tw - 8.0, rect.center().x() - tw / 2))
        by = rect.bottom() + 10 if rect.bottom() + th + 16 < self.height() else rect.top() - th - 10
        badge = QRectF(bx, by, tw, th)
        painter.setPen(QPen(QColor(255, 255, 255, 42), 1))
        painter.setBrush(QColor(10, 10, 12, 220))
        painter.drawRoundedRect(badge, 11, 11)
        painter.setPen(QColor(244, 244, 245))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)

    def _paint_release_halo(self, painter: QPainter, rect: QRectF) -> None:
        t = self._release_progress
        ease = 1.0 - (1.0 - t) ** 3
        expand = 10.0 * ease
        pulse = rect.adjusted(-expand, -expand, expand, expand)
        alpha = int(230 * (1.0 - t))
        center = rect.center()

        # Soft white flash inside cutout fading out
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, int(65 * (1.0 - t))))
        painter.drawRoundedRect(rect, 14, 14)

        # Expanding prismatic ring
        pen = QPen(self._animated_conical_brush(center, alpha), 3.0 + 4.0 * (1.0 - t))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(pulse, 16, 16)

        # Anchored bright border
        inner_pen = QPen(self._animated_conical_brush(center, 255), 3.0)
        painter.setPen(inner_pen)
        painter.drawRoundedRect(rect, 14, 14)

    def _paint_hint_pill(self, painter: QPainter) -> None:
        mode_text = "Rectangle mode" if self._using_box else "Circle mode"
        if self._hint_message:
            text = self._hint_message
        else:
            other_mode = "circle" if self._using_box else "rectangle"
            text = f"{mode_text}  ·  Drag to search  ·  Shift for {other_mode}  ·  Esc to cancel"

        font = QFont("Segoe UI Variable", 9, QFont.Weight.DemiBold)
        if not font.exactMatch():
            font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = fm.horizontalAdvance(text) + 46
        th = 36

        # Place on primary screen top-center
        from PySide6.QtGui import QGuiApplication

        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            pg = primary.geometry()
            local_pg = QRect(self.mapFromGlobal(pg.topLeft()), pg.size())
            cx = local_pg.center().x()
            top_y = local_pg.top() + 22
        else:
            cx = self.width() // 2
            top_y = 22

        pill_x = max(8.0, min(self.width() - tw - 8.0, cx - tw / 2))
        pill = QRectF(pill_x, top_y, tw, th)
        painter.setPen(QPen(QColor(255, 255, 255, 40), 1))
        painter.setBrush(QColor(10, 10, 12, 224))
        painter.drawRoundedRect(pill, 18, 18)

        # Glowing mini halo indicator dot inside pill
        dot_center = QPointF(pill.left() + 18, pill.center().y())
        dot_pen = QPen(self._animated_conical_brush(dot_center, 255), 2.5)
        painter.setPen(dot_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(dot_center, 5.5, 5.5)

        painter.setPen(QColor(240, 245, 255))
        text_rect = QRectF(pill.left() + 30, pill.top(), pill.width() - 38, pill.height())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

"""Paints annotation strokes onto a QPainter."""

from typing import List, Optional

from PySide6 import QtCore, QtGui

from reelmark.annotations.stroke import Stroke


def paint_strokes(
    painter: QtGui.QPainter,
    strokes: List[Stroke],
    rect: QtCore.QRectF,
    scale_hint: Optional[float] = None,
) -> None:
    """
    Draw strokes into `rect`, which is where the image currently lives.

    `scale_hint` overrides the width scale, used when burning annotations into
    an export at a different resolution than the screen.
    """
    if not strokes or rect.width() <= 0 or rect.height() <= 0:
        return

    scale = scale_hint if scale_hint is not None else rect.width()
    painter.save()
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

    for stroke in strokes:
        if not stroke.points:
            continue
        color = QtGui.QColor(stroke.color)
        width = max(1.0, stroke.width * scale)
        pen = QtGui.QPen(color, width)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

        def to_scene(point) -> QtCore.QPointF:
            return QtCore.QPointF(rect.x() + point[0] * rect.width(), rect.y() + point[1] * rect.height())

        if stroke.tool == "Text":
            font = painter.font()
            font.setPixelSize(max(8, int(width * 4)))
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(to_scene(stroke.points[0]), stroke.text)
            continue

        if stroke.tool == "Brush" or len(stroke.points) > 2:
            path = QtGui.QPainterPath(to_scene(stroke.points[0]))
            for point in stroke.points[1:]:
                path.lineTo(to_scene(point))
            painter.drawPath(path)
            continue

        if len(stroke.points) < 2:
            painter.drawPoint(to_scene(stroke.points[0]))
            continue

        start = to_scene(stroke.points[0])
        end = to_scene(stroke.points[-1])

        if stroke.tool == "Line":
            painter.drawLine(start, end)
        elif stroke.tool == "Arrow":
            painter.drawLine(start, end)
            _draw_arrow_head(painter, start, end, width, color)
        elif stroke.tool == "Rectangle":
            painter.drawRect(QtCore.QRectF(start, end).normalized())
        elif stroke.tool == "Ellipse":
            painter.drawEllipse(QtCore.QRectF(start, end).normalized())
        else:
            painter.drawLine(start, end)

    painter.restore()


def _draw_arrow_head(
    painter: QtGui.QPainter,
    start: QtCore.QPointF,
    end: QtCore.QPointF,
    width: float,
    color: QtGui.QColor,
) -> None:
    """Solid triangular head at the end of an arrow."""
    import math

    dx = end.x() - start.x()
    dy = end.y() - start.y()
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return
    size = max(width * 3.5, 8.0)
    angle = math.atan2(dy, dx)
    spread = math.radians(26)
    left = QtCore.QPointF(
        end.x() - size * math.cos(angle - spread), end.y() - size * math.sin(angle - spread)
    )
    right = QtCore.QPointF(
        end.x() - size * math.cos(angle + spread), end.y() - size * math.sin(angle + spread)
    )
    head = QtGui.QPolygonF([end, left, right])
    painter.save()
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(QtGui.QBrush(color))
    painter.drawPolygon(head)
    painter.restore()


def make_stroke(tool: str, color: str, width_pixels: float, rect_width: float) -> Stroke:
    """Create an empty stroke whose width is stored relative to the image."""
    scale = rect_width if rect_width > 0 else 1.0
    return Stroke(tool=tool, color=color, width=max(width_pixels, 1.0) / scale)

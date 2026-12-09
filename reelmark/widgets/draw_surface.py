"""Base widget that turns mouse input into annotation strokes."""

from typing import Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from reelmark.annotations.painting import make_stroke, paint_strokes
from reelmark.annotations.store import AnnotationStore
from reelmark.annotations.stroke import Stroke
from reelmark.constants import DEFAULT_ANNOTATION_COLOR, DEFAULT_BRUSH_WIDTH


class DrawSurface(QtWidgets.QWidget):
    """Common annotation behaviour for the viewer and the sketch pad."""

    strokeFinished = QtCore.Signal()
    textRequested = QtCore.Signal(float, float)

    def __init__(self, store: AnnotationStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.tool = "Brush"
        self.color = DEFAULT_ANNOTATION_COLOR
        self.brush_width = DEFAULT_BRUSH_WIDTH
        self.drawing_enabled = True

        self._active_stroke: Optional[Stroke] = None
        self._drawing = False
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

    # -- to be provided by subclasses -------------------------------------
    def canvas_rect(self) -> QtCore.QRectF:  # pragma: no cover
        raise NotImplementedError

    def annotation_key(self) -> Tuple[str, int]:  # pragma: no cover
        raise NotImplementedError

    # -- helpers ----------------------------------------------------------
    def normalized(self, position: QtCore.QPointF) -> Tuple[float, float]:
        rect = self.canvas_rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return (0.0, 0.0)
        return (
            (position.x() - rect.x()) / rect.width(),
            (position.y() - rect.y()) / rect.height(),
        )

    def current_strokes(self):
        key, frame = self.annotation_key()
        return self.store.strokes(key, frame)

    def paint_annotation_layer(self, painter: QtGui.QPainter) -> None:
        rect = self.canvas_rect()
        paint_strokes(painter, self.current_strokes(), rect)
        if self._active_stroke is not None:
            paint_strokes(painter, [self._active_stroke], rect)

    # -- interaction ------------------------------------------------------
    def begin_stroke(self, position: QtCore.QPointF) -> None:
        rect = self.canvas_rect()
        if self.tool == "Text":
            point = self.normalized(position)
            self.textRequested.emit(point[0], point[1])
            return
        self._active_stroke = make_stroke(self.tool, self.color, self.brush_width, rect.width())
        self._active_stroke.points = [self.normalized(position)]
        self._drawing = True

    def continue_stroke(self, position: QtCore.QPointF) -> None:
        if not self._drawing or self._active_stroke is None:
            return
        point = self.normalized(position)
        if self._active_stroke.tool == "Brush":
            last = self._active_stroke.points[-1]
            if abs(point[0] - last[0]) + abs(point[1] - last[1]) < 0.0008:
                return
            self._active_stroke.points.append(point)
        else:
            if len(self._active_stroke.points) == 1:
                self._active_stroke.points.append(point)
            else:
                self._active_stroke.points[-1] = point
        self.update()

    def end_stroke(self) -> None:
        if self._active_stroke is not None and self._drawing:
            key, frame = self.annotation_key()
            stroke = self._active_stroke
            if len(stroke.points) > 1 or stroke.tool == "Brush":
                self.store.add(key, frame, stroke)
                self.strokeFinished.emit()
        self._active_stroke = None
        self._drawing = False
        self.update()

    def erase_at(self, position: QtCore.QPointF) -> None:
        key, frame = self.annotation_key()
        x, y = self.normalized(position)
        rect = self.canvas_rect()
        radius = max(self.brush_width, 8.0) / max(rect.width(), 1.0)
        self.store.erase_at(key, frame, x, y, radius)
        self.update()

    def add_text(self, x: float, y: float, text: str) -> None:
        if not text.strip():
            return
        rect = self.canvas_rect()
        stroke = make_stroke("Text", self.color, self.brush_width, rect.width())
        stroke.points = [(x, y)]
        stroke.text = text
        key, frame = self.annotation_key()
        self.store.add(key, frame, stroke)
        self.update()

    def clear_current(self) -> None:
        key, frame = self.annotation_key()
        self.store.clear_frame(key, frame)
        self.update()

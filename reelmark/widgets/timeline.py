"""Timecode helpers and the timeline/scrubber widget."""

from typing import List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from reelmark.theme import (
    COLOR_ACCENT,
    COLOR_ACCENT_DARK,
    COLOR_BORDER,
    COLOR_PANEL_ALT,
    COLOR_TEXT,
    COLOR_TEXT_DIM,
)


def format_timecode(frame: int, fps: float, drop_frame: bool = False) -> str:
    """Frame number as HH:MM:SS:FF."""
    rate = int(round(fps)) if fps > 0 else 24
    rate = max(rate, 1)
    frame = max(int(frame), 0)
    hours = frame // (3600 * rate)
    minutes = (frame // (60 * rate)) % 60
    seconds = (frame // rate) % 60
    frames = frame % rate
    separator = ";" if drop_frame else ":"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{frames:02d}"


def format_seconds(frame: int, fps: float) -> str:
    """Frame number as M:SS.mmm, handy for a quick duration read."""
    if fps <= 0:
        fps = 24.0
    total = frame / fps
    minutes = int(total // 60)
    seconds = total - minutes * 60
    return f"{minutes:d}:{seconds:06.3f}"


def parse_time_input(text: str, fps: float) -> Optional[int]:
    """Accept either a frame number or HH:MM:SS:FF and return a frame."""
    text = text.strip()
    if not text:
        return None
    if ":" in text or ";" in text:
        parts = text.replace(";", ":").split(":")
        try:
            values = [int(part) for part in parts]
        except ValueError:
            return None
        rate = max(int(round(fps)), 1)
        while len(values) < 4:
            values.insert(0, 0)
        hours, minutes, seconds, frames = values[-4:]
        return ((hours * 60 + minutes) * 60 + seconds) * rate + frames
    try:
        return int(round(float(text)))
    except ValueError:
        return None


class TimelineWidget(QtWidgets.QWidget):
    """Frame ruler with playhead, in/out range and annotation markers."""

    frameChanged = QtCore.Signal(int)
    inOutChanged = QtCore.Signal(int, int)
    scrubStarted = QtCore.Signal()
    scrubFinished = QtCore.Signal()

    TRACK_HEIGHT = 16
    MARGIN = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(58)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)

        self._first = 1
        self._last = 1
        self._current = 1
        self._in_point = 1
        self._out_point = 1
        self._fps = 24.0
        self._mode = "frames"  # or "timecode"
        self._annotated: List[int] = []
        self._cached_runs: List[Tuple[int, int]] = []
        self._hover_frame: Optional[int] = None
        self._scrubbing = False

    # -- configuration ----------------------------------------------------
    def set_range(self, first: int, last: int) -> None:
        self._first = int(first)
        self._last = max(int(last), int(first))
        self._in_point = self._first
        self._out_point = self._last
        self._current = min(max(self._current, self._first), self._last)
        self.update()

    def set_fps(self, fps: float) -> None:
        self._fps = float(fps) if fps and fps > 0 else 24.0
        self.update()

    def set_display_mode(self, mode: str) -> None:
        self._mode = "timecode" if mode == "timecode" else "frames"
        self.update()

    def display_mode(self) -> str:
        return self._mode

    def toggle_display_mode(self) -> str:
        self.set_display_mode("frames" if self._mode == "timecode" else "timecode")
        return self._mode

    def set_cached_runs(self, runs) -> None:
        """
        Contiguous spans of cached frames, drawn as a bar under the track.

        Runs rather than frames: the cache already knows where its spans are,
        and this used to sort the whole list on every single cached frame.
        """
        runs = list(runs)
        if runs == self._cached_runs:
            return
        self._cached_runs = runs
        self.update()

    def set_cached_frames(self, frames: List[int]) -> None:
        """Convenience wrapper for callers that only hold a frame list."""
        frames = sorted(frames)
        runs = []
        if frames:
            start = previous = frames[0]
            for frame in frames[1:]:
                if frame == previous + 1:
                    previous = frame
                    continue
                runs.append((start, previous))
                start = previous = frame
            runs.append((start, previous))
        self.set_cached_runs(runs)

    def set_annotated_frames(self, frames: List[int]) -> None:
        self._annotated = sorted(frames)
        self.update()

    def set_in_point(self, frame: Optional[int] = None) -> None:
        frame = self._current if frame is None else frame
        self._in_point = min(max(int(frame), self._first), self._out_point)
        self.inOutChanged.emit(self._in_point, self._out_point)
        self.update()

    def set_out_point(self, frame: Optional[int] = None) -> None:
        frame = self._current if frame is None else frame
        self._out_point = max(min(int(frame), self._last), self._in_point)
        self.inOutChanged.emit(self._in_point, self._out_point)
        self.update()

    def reset_in_out(self) -> None:
        self._in_point, self._out_point = self._first, self._last
        self.inOutChanged.emit(self._in_point, self._out_point)
        self.update()

    # -- state ------------------------------------------------------------
    @property
    def first_frame(self) -> int:
        return self._first

    @property
    def last_frame(self) -> int:
        return self._last

    @property
    def in_point(self) -> int:
        return self._in_point

    @property
    def out_point(self) -> int:
        return self._out_point

    @property
    def current_frame(self) -> int:
        return self._current

    def set_current_frame(self, frame: int, emit: bool = False) -> None:
        frame = int(min(max(frame, self._first), self._last))
        if frame == self._current:
            return
        self._current = frame
        if emit:
            self.frameChanged.emit(frame)
        self.update()

    def label_for(self, frame: int) -> str:
        if self._mode == "timecode":
            return format_timecode(frame, self._fps)
        return str(frame)

    # -- geometry ---------------------------------------------------------
    def _track_rect(self) -> QtCore.QRectF:
        return QtCore.QRectF(
            self.MARGIN,
            self.height() - self.TRACK_HEIGHT - 14,
            max(1, self.width() - 2 * self.MARGIN),
            self.TRACK_HEIGHT,
        )

    def _frame_to_x(self, frame: float) -> float:
        track = self._track_rect()
        span = max(1, self._last - self._first)
        return track.x() + (frame - self._first) / span * track.width()

    def _x_to_frame(self, x: float) -> int:
        track = self._track_rect()
        span = max(1, self._last - self._first)
        position = (x - track.x()) / max(1.0, track.width())
        return int(round(self._first + position * span))

    # -- painting ---------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        track = self._track_rect()

        # Track background.
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(COLOR_PANEL_ALT))
        painter.drawRoundedRect(track, 3, 3)

        # In / out range.
        if self._in_point > self._first or self._out_point < self._last:
            left = self._frame_to_x(self._in_point)
            right = self._frame_to_x(self._out_point)
            painter.setBrush(QtGui.QColor(COLOR_ACCENT_DARK))
            painter.setOpacity(0.35)
            painter.drawRoundedRect(
                QtCore.QRectF(left, track.y(), max(2.0, right - left), track.height()), 3, 3
            )
            painter.setOpacity(1.0)

        self._paint_cached(painter, track)
        self._paint_ticks(painter, track)
        self._paint_annotations(painter, track)
        self._paint_playhead(painter, track)
        painter.end()

    def _paint_ticks(self, painter: QtGui.QPainter, track: QtCore.QRectF) -> None:
        span = max(1, self._last - self._first)
        metrics = QtGui.QFontMetrics(painter.font())
        sample = self.label_for(self._last)
        label_width = metrics.horizontalAdvance(sample) + 26
        max_labels = max(2, int(track.width() // max(label_width, 1)))

        step = self._nice_step(span / max_labels)
        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM)))

        frame = self._first - (self._first % step) if step else self._first
        if frame < self._first:
            frame += step
        while frame <= self._last:
            x = self._frame_to_x(frame)
            painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_BORDER)))
            painter.drawLine(QtCore.QPointF(x, track.y() - 5), QtCore.QPointF(x, track.y()))
            painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM)))
            text = self.label_for(frame)
            width = metrics.horizontalAdvance(text)
            painter.drawText(QtCore.QPointF(x - width / 2, track.y() - 9), text)
            frame += step

    def _nice_step(self, raw: float) -> int:
        """Round a tick spacing up to something a human would choose."""
        if raw <= 1:
            return 1
        rate = max(int(round(self._fps)), 1)
        candidates = [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000]
        if self._mode == "timecode":
            candidates = sorted(set(candidates + [rate, rate * 2, rate * 5, rate * 10, rate * 30, rate * 60]))
        for candidate in candidates:
            if candidate >= raw:
                return candidate
        return int(raw)

    def _paint_cached(self, painter: QtGui.QPainter, track: QtCore.QRectF) -> None:
        if not self._cached_runs:
            return
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(COLOR_ACCENT_DARK))
        painter.setOpacity(0.55)
        for start, end in self._cached_runs:
            left = self._frame_to_x(start)
            right = self._frame_to_x(end)
            painter.drawRect(QtCore.QRectF(left, track.y() + 1, max(1.5, right - left), 3.0))
        painter.setOpacity(1.0)

    def _paint_annotations(self, painter: QtGui.QPainter, track: QtCore.QRectF) -> None:
        if not self._annotated:
            return
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(COLOR_ACCENT))
        for frame in self._annotated:
            if not (self._first <= frame <= self._last):
                continue
            x = self._frame_to_x(frame)
            painter.drawRoundedRect(QtCore.QRectF(x - 1.5, track.bottom() - 5, 3.0, 5.0), 1.2, 1.2)

    def _paint_playhead(self, painter: QtGui.QPainter, track: QtCore.QRectF) -> None:
        x = self._frame_to_x(self._current)

        if self._hover_frame is not None and self._hover_frame != self._current:
            hover_x = self._frame_to_x(self._hover_frame)
            painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM), 1, QtCore.Qt.PenStyle.DashLine))
            painter.drawLine(
                QtCore.QPointF(hover_x, track.y() - 2), QtCore.QPointF(hover_x, track.bottom() + 2)
            )

        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_ACCENT), 2))
        painter.drawLine(QtCore.QPointF(x, track.y() - 3), QtCore.QPointF(x, track.bottom() + 3))

        head = QtGui.QPolygonF(
            [
                QtCore.QPointF(x, track.y() - 3),
                QtCore.QPointF(x - 5, track.y() - 11),
                QtCore.QPointF(x + 5, track.y() - 11),
            ]
        )
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(COLOR_ACCENT))
        painter.drawPolygon(head)

        label = self.label_for(self._current)
        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT)))
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        metrics = QtGui.QFontMetrics(font)
        width = metrics.horizontalAdvance(label)
        text_x = min(max(x - width / 2, 2), self.width() - width - 2)
        painter.drawText(QtCore.QPointF(text_x, track.bottom() + 15), label)

    # -- interaction ------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._scrubbing = True
            self.scrubStarted.emit()
            self.set_current_frame(self._x_to_frame(event.position().x()), emit=True)
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        frame = self._x_to_frame(event.position().x())
        self._hover_frame = min(max(frame, self._first), self._last)
        if self._scrubbing:
            self.set_current_frame(frame, emit=True)
        self.setToolTip(f"Frame {self._hover_frame}   ·   {format_timecode(self._hover_frame, self._fps)}")
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._scrubbing:
            self._scrubbing = False
            self.scrubFinished.emit()
        event.accept()

    def leaveEvent(self, event) -> None:
        self._hover_frame = None
        self.update()

    def wheelEvent(self, event) -> None:
        delta = 1 if event.angleDelta().y() < 0 else -1
        self.set_current_frame(self._current + delta, emit=True)
        event.accept()

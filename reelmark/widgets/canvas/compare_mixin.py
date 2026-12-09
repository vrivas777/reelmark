"""A/B compare, wipe and overlay guides (checker, letterbox, safe area) for ImageCanvas."""

from typing import Optional

import numpy as np
from PySide6 import QtCore, QtGui

from reelmark._optional import cv2
from reelmark.color.grade import float_to_display, grade_linear
from reelmark.color.lut import quantize
from reelmark.color.ocio import (
    OCIO_QUALITY_OFF,
    OCIO_QUALITY_ON_PAUSE,
    ocio_apply_processor,
    ocio_available,
    ocio_to_linear_float,
)
from reelmark.playback.cache import PlaybackCache
from reelmark.theme import COLOR_ACCENT


class CanvasCompareMixin:
    """A/B compare, wipe and overlay guides (checker, letterbox, safe area) for ImageCanvas."""

    def compare_frame_number(self) -> int:
        """Which frame of the B source lines up with the current A frame."""
        if self.compare_source is None:
            return 0
        target = self._frame_number + self.compare_offset
        return int(min(max(target, self.compare_source.first_frame), self.compare_source.last_frame))

    def compare_cache_key(self):
        """What the B cache depends on: which clip, and at what size."""
        source = self.compare_source
        return ((source.path if source is not None else ""),) + self.cache_size()

    def render_compare_for_cache(self, number: int) -> Optional[np.ndarray]:
        """Decode, fit and quantize one B frame, from a worker thread."""
        source = self.compare_source
        if source is None:
            return None
        frame = source.read_direct(number)
        if frame is None:
            return None
        target = self.cache_size()
        if cv2 is not None and target[0] > 0 and target != (frame.shape[1], frame.shape[0]):
            frame = cv2.resize(frame, target, interpolation=cv2.INTER_AREA)
        return quantize(frame)

    def start_compare_caching(self) -> None:
        """Fill the B cache, on the same terms as the A cache."""
        source = self.compare_source
        if (
            not self.cache_fillable()
            or self.compare_mode == "Off"
            or source is None
            or not getattr(source, "cacheable", False)
        ):
            if self.compare_cache is not None:
                self.compare_cache.stop()
            return
        if self.compare_cache is None:
            self.compare_cache = PlaybackCache(self)
            self.compare_cache.enabled = True
        workers = int(getattr(source, "preferred_workers", 0) or 0) or self.default_workers()
        self.compare_cache.fill(
            self.render_compare_for_cache,
            self.compare_cache_key(),
            source.first_frame,
            source.last_frame,
            self.compare_frame_number(),
            workers,
        )

    def _render_compare_region(self, crop, zoom: float, shape) -> Optional[np.ndarray]:
        """The same crop taken from the B source, graded with B's own grade."""
        source = self.compare_source
        if source is None:
            return None

        bgr_a = bool(self.source is not None and getattr(self.source, "bgr", False))
        bgr_b = bool(getattr(source, "bgr", False))

        # B is cached exactly like A, at the same fitted size, so a wipe costs
        # two table lookups instead of two full decodes.
        cache = self.compare_cache
        if cache is not None and cache.matches(self.compare_cache_key()):
            cached = cache.get(self.compare_frame_number())
            if cached is not None:
                rgb = self.engine.render(cached, self.compare_params, bgr=bgr_b)
                if bgr_b != bgr_a:
                    rgb = np.ascontiguousarray(rgb[:, :, ::-1])
                if cv2 is not None and (rgb.shape[1], rgb.shape[0]) != (shape[1], shape[0]):
                    rgb = cv2.resize(rgb, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
                return np.ascontiguousarray(rgb)

        # The B side is never decoded here either. If its cache has not
        # reached this frame yet the wipe simply shows A until it does, which
        # is a moment of missing comparison rather than a frozen window.
        frame = source.cached_frame(self.compare_frame_number())
        if frame is None:
            self.start_compare_caching()
            return None

        height, width = frame.shape[:2]
        # B may be a different resolution; sample the equivalent relative area.
        scale_x = width / max(self.source.width, 1)
        scale_y = height / max(self.source.height, 1)
        x0 = int(max(0, crop.x() * scale_x))
        y0 = int(max(0, crop.y() * scale_y))
        x1 = int(min(width, (crop.x() + crop.width()) * scale_x))
        y1 = int(min(height, (crop.y() + crop.height()) * scale_y))
        if x1 <= x0 or y1 <= y0:
            return None
        region = frame[y0:y1, x0:x1]

        if cv2 is not None and (region.shape[1], region.shape[0]) != (shape[1], shape[0]):
            region = cv2.resize(
                region,
                (shape[1], shape[0]),
                interpolation=cv2.INTER_LINEAR if self.fast_mode else cv2.INTER_AREA,
            )

        bgr_b = bool(getattr(source, "bgr", False))
        rgb = self.engine.render(quantize(region), self.compare_params, bgr=bgr_b)
        bgr_a = bool(self.source is not None and getattr(self.source, "bgr", False))
        if bgr_b != bgr_a:
            rgb = np.ascontiguousarray(rgb[:, :, ::-1])
        return rgb

    def _composite_compare(self, rgb: np.ndarray, crop, zoom: float, bgr: bool) -> np.ndarray:
        """Blend the A and B renders according to the compare mode."""
        if self.compare_mode == "Off" or self.compare_source is None:
            return rgb
        other = self._render_compare_region(crop, zoom, rgb.shape)
        if other is None:
            return rgb

        if self.compare_mode == "B only":
            return other

        if self.compare_mode == "Difference":
            difference = np.abs(rgb.astype(np.int16) - other.astype(np.int16))
            return np.ascontiguousarray(np.clip(difference, 0, 255).astype(np.uint8))

        # Wipe: A on one side of the line, B on the other.
        result = rgb.copy()
        if self.wipe_vertical:
            split = int(round(self.wipe_position * rgb.shape[1]))
            split = min(max(split, 0), rgb.shape[1])
            result[:, split:] = other[:, split:]
        else:
            split = int(round(self.wipe_position * rgb.shape[0]))
            split = min(max(split, 0), rgb.shape[0])
            result[split:, :] = other[split:, :]
        return result

    def _paint_checker(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        """A two-tone checkerboard clipped to the image rectangle."""
        size = 16
        light = QtGui.QColor("#3a3a3a")
        dark = QtGui.QColor("#2a2a2a")
        painter.save()
        painter.setClipRect(rect)
        painter.fillRect(rect, dark)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(light)
        y = int(rect.top())
        row = 0
        while y < rect.bottom():
            x = int(rect.left()) + (size if row % 2 else 0)
            while x < rect.right():
                painter.drawRect(x, y, size, size)
                x += size * 2
            y += size
            row += 1
        painter.restore()

    def _paint_letterbox(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        """Darken the area outside the target aspect ratio."""
        ratio = max(0.1, self.letterbox_ratio)
        current = rect.width() / max(rect.height(), 1e-6)
        painter.save()
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        # Solid black, the way every review tool masks off-frame area: a
        # translucent bar defeats the purpose, which is to judge the frame as
        # the audience will see it.
        mask = QtGui.QColor(0, 0, 0, 255)
        if ratio > current:
            # Target is wider: bars top and bottom.
            inner_h = rect.width() / ratio
            bar = (rect.height() - inner_h) / 2.0
            painter.fillRect(QtCore.QRectF(rect.left(), rect.top(), rect.width(), bar), mask)
            painter.fillRect(QtCore.QRectF(rect.left(), rect.bottom() - bar, rect.width(), bar), mask)
        else:
            # Target is narrower: bars left and right.
            inner_w = rect.height() * ratio
            bar = (rect.width() - inner_w) / 2.0
            painter.fillRect(QtCore.QRectF(rect.left(), rect.top(), bar, rect.height()), mask)
            painter.fillRect(QtCore.QRectF(rect.right() - bar, rect.top(), bar, rect.height()), mask)
        painter.restore()

    def _paint_safe_area(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        """Action safe (90%) and title safe (80%) guides, broadcast standard."""
        painter.save()
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        for fraction, colour in ((0.90, "#4aa8a3"), (0.80, "#4aa8a3")):
            inset_x = rect.width() * (1 - fraction) / 2.0
            inset_y = rect.height() * (1 - fraction) / 2.0
            guide = rect.adjusted(inset_x, inset_y, -inset_x, -inset_y)
            pen = QtGui.QPen(QtGui.QColor(colour))
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.drawRect(guide)
        # Centre cross.
        pen = QtGui.QPen(QtGui.QColor("#4aa8a3"))
        pen.setWidthF(1.0)
        painter.setPen(pen)
        cx, cy = rect.center().x(), rect.center().y()
        painter.drawLine(QtCore.QPointF(cx - 12, cy), QtCore.QPointF(cx + 12, cy))
        painter.drawLine(QtCore.QPointF(cx, cy - 12), QtCore.QPointF(cx, cy + 12))
        painter.restore()

    def set_checker(self, on: bool) -> None:
        self.show_checker = bool(on)
        self.update()

    def set_safe_area(self, on: bool) -> None:
        self.show_safe_area = bool(on)
        self.update()

    def set_letterbox(self, on: bool, ratio: Optional[float] = None) -> None:
        self.show_letterbox = bool(on)
        if ratio is not None:
            self.letterbox_ratio = float(ratio)
        self.update()

    def set_flip_alpha(self, on: bool) -> None:
        self._flip_alpha = bool(on)
        self._display_key = None
        self.update()

    def _paint_wipe_handle(self, painter: QtGui.QPainter) -> None:
        """The draggable line, drawn over the image."""
        if self.compare_mode != "Wipe" or self.compare_source is None:
            return
        rect = self._image_rect
        if rect.width() <= 0:
            return
        pen = QtGui.QPen(QtGui.QColor(COLOR_ACCENT), 2)
        painter.setPen(pen)
        if self.wipe_vertical:
            x = rect.x() + self.wipe_position * rect.width()
            painter.drawLine(QtCore.QPointF(x, rect.top()), QtCore.QPointF(x, rect.bottom()))
            centre = QtCore.QPointF(x, rect.center().y())
        else:
            y = rect.y() + self.wipe_position * rect.height()
            painter.drawLine(QtCore.QPointF(rect.left(), y), QtCore.QPointF(rect.right(), y))
            centre = QtCore.QPointF(rect.center().x(), y)
        painter.setBrush(QtGui.QBrush(QtGui.QColor(COLOR_ACCENT)))
        painter.drawEllipse(centre, 6, 6)

    def _near_wipe(self, position: QtCore.QPointF) -> bool:
        if self.compare_mode != "Wipe" or self.compare_source is None:
            return False
        rect = self._image_rect
        if rect.width() <= 0:
            return False
        if self.wipe_vertical:
            return abs(position.x() - (rect.x() + self.wipe_position * rect.width())) < 12
        return abs(position.y() - (rect.y() + self.wipe_position * rect.height())) < 12

    def _set_wipe_from(self, position: QtCore.QPointF) -> None:
        rect = self._image_rect
        if rect.width() <= 0:
            return
        if self.wipe_vertical:
            value = (position.x() - rect.x()) / rect.width()
        else:
            value = (position.y() - rect.y()) / rect.height()
        self.wipe_position = float(min(max(value, 0.0), 1.0))
        self._display_key = None
        self.update()
        self.wipeMoved.emit(self.wipe_position)

    def _ocio_should_apply(self) -> bool:
        """Whether the OCIO transform runs for this repaint."""
        if self.ocio is None or not ocio_available():
            return False
        quality = self.params.ocio_quality
        if quality == OCIO_QUALITY_OFF:
            return False
        if quality == OCIO_QUALITY_ON_PAUSE and self.fast_mode:
            return False
        return bool(
            (self.ocio.loaded and self.params.ocio_display and self.params.ocio_view) or self.params.lut_path
        )

    def _render_through_ocio(self, region: np.ndarray, bgr: bool) -> np.ndarray:
        """Grade in scene linear, then let OCIO own the display transform."""
        linear = ocio_to_linear_float(region)
        if bgr:
            linear = np.ascontiguousarray(linear[:, :, ::-1])
        linear = grade_linear(linear, self.params)

        if self.params.lut_path:
            processor = self.ocio.file_processor(self.params.lut_path, not self.params.lut_inverse)
            linear = ocio_apply_processor(processor, linear)

        if self.ocio.loaded and self.params.ocio_display and self.params.ocio_view:
            processor = self.ocio.display_processor(
                self.params.ocio_input, self.params.ocio_display, self.params.ocio_view
            )
            linear = ocio_apply_processor(processor, linear)

        if bgr:
            linear = np.ascontiguousarray(linear[:, :, ::-1])
        return float_to_display(linear, self.params, bgr)

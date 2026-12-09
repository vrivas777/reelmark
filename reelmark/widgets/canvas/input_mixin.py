"""Painting, HUD and mouse/keyboard input for ImageCanvas."""

from typing import Optional

from PySide6 import QtCore, QtGui

from reelmark.annotations.painting import paint_strokes
from reelmark.color.grade import render_exact, sample_pixel
from reelmark.theme import COLOR_ACCENT, COLOR_TEXT_DIM, COLOR_VIEWER_BG


class CanvasInputMixin:
    """Painting, HUD and mouse/keyboard input for ImageCanvas."""

    def paintEvent(self, event) -> None:
        """
        Paint the viewer.

        The picture is built first, with no painter and no foreign OpenGL
        context in play. Making the offscreen shader context current while a
        QPainter is already active on this widget is an access violation on
        Windows rather than an exception, which is why turning the GPU on used
        to close the application outright.

        The painting itself is wrapped so a failure can never leave the
        painter open: an unfinished painter turns one error into an endless
        flood of backing store warnings and a window that never draws again.
        """
        self._prepare_error = None
        try:
            self._prepare_display()
        except Exception as error:  # noqa: BLE001
            self._prepare_error = error
            self._display_image = None
            self._display_key = None

        painter = QtGui.QPainter(self)
        try:
            if self._prepare_error is not None:
                self._paint_error(painter, self._prepare_error)
            else:
                self._paint(painter)
        except Exception as error:  # noqa: BLE001
            self._paint_error(painter, error)
        finally:
            painter.end()

    def _paint_error(self, painter: QtGui.QPainter, error: Exception) -> None:
        """Report a paint failure once, on screen, instead of spamming stderr."""
        message = f"{type(error).__name__}: {error}"
        if message != self._last_paint_error:
            self._last_paint_error = message
            print(f"[Reelmark] paint failed: {message}", flush=True)
        painter.fillRect(self.rect(), QtGui.QColor(COLOR_VIEWER_BG))
        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM)))
        painter.drawText(
            self.rect(),
            QtCore.Qt.AlignmentFlag.AlignCenter,
            "This frame could not be drawn.\n\n"
            f"{message}\n\n"
            "Turning the GPU checkbox off returns to the CPU path.",
        )

    def _prepare_display(self) -> None:
        """
        Work out what pixels to draw, before any painter exists.

        Everything expensive or unsafe lives here: the decode, the resize, the
        grade and, when it is on, the shader.
        """
        self._display_ready = False

        cached_available = (
            self._can_use_cache()
            and self.cache.matches(self.cache_key())
            and self.cache.has(self._frame_number)
        )

        if self.source is None or (self._frame is None and not cached_available):
            return

        image_rect, crop = self._compute_geometry()
        self._image_rect = image_rect
        zoom = self._effective_zoom()
        self._display_crop = crop
        self._display_zoom = zoom

        key = (
            self._frame_number,
            round(zoom, 6),
            crop.x(),
            crop.y(),
            crop.width(),
            crop.height(),
            self.params.lut_key(self.source_is_float(), 0),
            round(self.params.saturation, 5),
            self.params.channel,
            self.fast_mode,
            self.params.ocio_quality,
            self.params.ocio_input,
            self.params.ocio_display,
            self.params.ocio_view,
            self.params.lut_path,
            self.params.lut_inverse,
            self.compare_mode,
            id(self.compare_source),
            self.compare_offset,
            round(self.wipe_position, 4),
            self.wipe_vertical,
            self.use_gpu,
        )
        if key != self._display_key or self._display_image is None:
            was_from_cache = self._display_from_cache
            self._display_from_cache = False
            built = self._build_display_image(crop, zoom)
            if built is not None and not isinstance(built, QtGui.QImage):
                built = None  # belt and braces: producers must return QImage
            if built is None:
                # The picture is not ready yet. Hold the last one and leave the
                # key alone so the next paint tries again, rather than clearing
                # the viewer and flashing black on every scrub.
                self._display_from_cache = was_from_cache
                if self._display_image is None:
                    return
            else:
                self._display_image = built
                self._display_key = key

        self._display_ready = True

    def _paint(self, painter: QtGui.QPainter) -> None:
        painter.fillRect(self.rect(), QtGui.QColor(COLOR_VIEWER_BG))

        if not self._display_ready:
            self._paint_placeholder(painter)
            return

        image_rect = self._image_rect
        crop = self._display_crop
        zoom = self._display_zoom

        # The checkerboard sits behind the picture so transparent areas read as
        # a checker rather than as black, the standard way to see an alpha.
        if self.show_checker:
            self._paint_checker(painter, image_rect)

        if self._display_image is not None:
            if self._display_from_cache and self._fit:
                # Cached frames are held at the cache resolution, which is not
                # the widget size, so they are scaled into place here rather
                # than the cache being thrown away every time the window moves.
                target = QtCore.QRectF(image_rect)
                painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)
            else:
                target = QtCore.QRectF(
                    image_rect.x() + crop.x() * zoom,
                    image_rect.y() + crop.y() * zoom,
                    self._display_image.width(),
                    self._display_image.height(),
                )
            painter.drawImage(target, self._display_image)
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, False)

        # Frame border.
        painter.setPen(QtGui.QPen(QtGui.QColor("#2c333b"), 1))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRect(image_rect)

        # Guides sit on top of the picture but under the annotations, so a note
        # drawn on a framing problem stays visible over the mask.
        if self.show_letterbox:
            self._paint_letterbox(painter, image_rect)
        if self.show_safe_area:
            self._paint_safe_area(painter, image_rect)

        self._paint_wipe_handle(painter)
        self.paint_annotation_layer(painter)

        if self.show_hud:
            self._paint_hud(painter)

    def _paint_placeholder(self, painter: QtGui.QPainter) -> None:
        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM)))
        font = painter.font()
        font.setPointSize(11)
        painter.setFont(font)
        painter.drawText(
            self.rect(),
            QtCore.Qt.AlignmentFlag.AlignCenter,
            "Open a shot, a sequence or a movie to start the review\n\nFile > Open Media, or drop files here",
        )

    def _paint_hud(self, painter: QtGui.QPainter) -> None:
        if self.source is None:
            return
        text = (
            f"{self.source.name}   ·   frame {self._frame_number}   ·   {int(self._effective_zoom() * 100)}%"
        )
        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM)))
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        painter.drawText(QtCore.QPointF(10, self.height() - 10), text)

        key, frame = self.annotation_key()
        if self.store.has_annotations(key, frame):
            painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_ACCENT)))
            painter.drawText(QtCore.QPointF(10, 18), "ANNOTATED")

    def canvas_rect(self) -> QtCore.QRectF:
        return self._image_rect

    # -- export -----------------------------------------------------------
    def export_frame_image(self, with_annotations: bool = True) -> Optional[QtGui.QImage]:
        """Full resolution render of the current frame for saving out."""
        if self._ensure_frame() is None:
            return None
        bgr = bool(self.source is not None and getattr(self.source, "bgr", False))
        rgb = render_exact(self._frame, self.params, bgr=bgr)
        image = self.to_qimage(rgb, bgr)
        # Both were undefined here, so every call raised NameError and the
        # folder export quietly wrote nothing.
        width, height = image.width(), image.height()
        if with_annotations:
            painter = QtGui.QPainter(image)
            paint_strokes(
                painter,
                self.current_strokes(),
                QtCore.QRectF(0, 0, width, height),
                scale_hint=width,
            )
            painter.end()
        return image

    # -- interaction ------------------------------------------------------
    def _is_pan_gesture(self, event) -> bool:
        return (
            event.button() == QtCore.Qt.MouseButton.MiddleButton
            or self._space_held
            or self.tool == "Pan"
            or not self.drawing_enabled
        )

    def mousePressEvent(self, event) -> None:
        if self.source is None:
            return
        if self._near_wipe(event.position()) and event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._dragging_wipe = True
            self._set_wipe_from(event.position())
            return
        if self._is_pan_gesture(event):
            self._panning = True
            self._pan_origin = event.position()
            self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
            return
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            if self.tool == "Eraser":
                self.erase_at(event.position())
            else:
                self.begin_stroke(event.position())

    def mouseMoveEvent(self, event) -> None:
        if self._dragging_wipe:
            self._set_wipe_from(event.position())
            return
        if self._panning:
            delta = event.position() - self._pan_origin
            self._pan_origin = event.position()
            if self.source is not None:
                zoom = self._effective_zoom()
                self._fit = False
                self._zoom = zoom
                self._center = QtCore.QPointF(
                    self._center.x() - delta.x() / max(self.source.width * zoom, 1),
                    self._center.y() - delta.y() / max(self.source.height * zoom, 1),
                )
                self._clamp_center()
                self._display_key = None
                self.update()
                self.viewChanged.emit()
            return

        if event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            if self.tool == "Eraser":
                self.erase_at(event.position())
            else:
                self.continue_stroke(event.position())

        self._emit_pixel(event.position())

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging_wipe:
            self._dragging_wipe = False
            return
        if self._panning:
            self._panning = False
            self.unsetCursor()
            return
        self.end_stroke()

    def wheelEvent(self, event) -> None:
        if self.source is None:
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom_by(factor, event.position())
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == QtCore.Qt.Key.Key_Space:
            self._space_held = True
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == QtCore.Qt.Key.Key_Space:
            self._space_held = False
        super().keyReleaseEvent(event)

    def _emit_pixel(self, position: QtCore.QPointF) -> None:
        if self._image_rect.width() <= 0:
            return
        zoom = self._effective_zoom()
        x = int((position.x() - self._image_rect.x()) / zoom)
        y = int((position.y() - self._image_rect.y()) / zoom)
        # Never decode for a readout. Moving the mouse across the picture used
        # to trigger a full 4K read per motion event, which froze the window
        # just as hard as zooming did.
        frame = (
            self._frame if self._frame is not None and self._frame_loaded_for == self._frame_number else None
        )
        values = sample_pixel(frame, x, y)
        self.pixelHovered.emit(x, y, values)

    def resizeEvent(self, event) -> None:
        self._display_key = None
        super().resizeEvent(event)
        # The cache resolution no longer depends on the window, so resizing or
        # going full screen cannot invalidate it. Only a genuine key change
        # (a different clip, a different budget) asks for a refill.
        if self.cache_fillable() and not self.cache.matches(self.cache_key()):
            self.cacheStale.emit()

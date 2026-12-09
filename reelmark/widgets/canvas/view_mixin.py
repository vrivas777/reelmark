"""Zoom, pan, flip and display-image building for ImageCanvas."""

from typing import Optional, Tuple

import numpy as np
from PySide6 import QtCore, QtGui

from reelmark._optional import cv2
from reelmark.color.lut import FrameIndex, quantize


class CanvasViewMixin:
    """Zoom, pan, flip and display-image building for ImageCanvas."""

    # -- zoom and pan -----------------------------------------------------
    @property
    def zoom(self) -> float:
        return self._zoom

    def fit_to_window(self) -> None:
        self._fit = True
        self._center = QtCore.QPointF(0.5, 0.5)
        self._display_key = None
        self.update()
        self.zoomChanged.emit(self._effective_zoom())
        self.viewChanged.emit()

    def set_zoom(self, zoom: float, anchor: Optional[QtCore.QPointF] = None) -> None:
        if self.source is None:
            return
        previous = self._effective_zoom()
        zoom = float(min(max(zoom, self.MIN_ZOOM), self.MAX_ZOOM))

        if anchor is not None and self._image_rect.width() > 0:
            # Keep the pixel under the cursor in place.
            u = (anchor.x() - self._image_rect.x()) / self._image_rect.width()
            v = (anchor.y() - self._image_rect.y()) / self._image_rect.height()
            offset_x = (u - 0.5) * (self.width() / previous) / max(self.source.width, 1)
            offset_y = (v - 0.5) * (self.height() / previous) / max(self.source.height, 1)
            centre = QtCore.QPointF(
                self._center.x() + offset_x * (1.0 - previous / zoom),
                self._center.y() + offset_y * (1.0 - previous / zoom),
            )
            self._center = centre

        # Zooming out past the fit size has to put fit mode back on. Without
        # this, one zoom in left the viewer stuck outside the cache for the
        # rest of the session: the picture looked the same, and every frame
        # decoded again from disk.
        self._fit = zoom <= self._fit_zoom() * 1.001
        self._zoom = zoom
        self._clamp_center()
        self._display_key = None
        self.update()
        self.zoomChanged.emit(zoom)
        self.viewChanged.emit()

    def zoom_by(self, factor: float, anchor: Optional[QtCore.QPointF] = None) -> None:
        self.set_zoom(self._effective_zoom() * factor, anchor)

    def _fit_zoom(self) -> float:
        if self.source is None or not self.source.width or not self.source.height:
            return 1.0
        return min(self.width() / self.source.width, self.height() / self.source.height) or 1.0

    def _effective_zoom(self) -> float:
        return self._fit_zoom() if self._fit else self._zoom

    def _clamp_center(self) -> None:
        self._center = QtCore.QPointF(
            min(max(self._center.x(), -0.5), 1.5), min(max(self._center.y(), -0.5), 1.5)
        )

    # -- rendering --------------------------------------------------------
    def _compute_geometry(self) -> Tuple[QtCore.QRectF, QtCore.QRect]:
        """Where the image lands on screen, and which source pixels are visible."""
        if self.source is None:
            return QtCore.QRectF(), QtCore.QRect()

        if self._frame is not None:
            height, width = self._frame.shape[:2]
        else:
            width, height = self.source.width, self.source.height
        zoom = self._effective_zoom()
        display_width = width * zoom
        display_height = height * zoom

        if self._fit:
            left = (self.width() - display_width) / 2.0
            top = (self.height() - display_height) / 2.0
        else:
            left = self.width() / 2.0 - self._center.x() * display_width
            top = self.height() / 2.0 - self._center.y() * display_height

        image_rect = QtCore.QRectF(left, top, display_width, display_height)

        visible = image_rect.intersected(QtCore.QRectF(self.rect()))
        if visible.isEmpty():
            return image_rect, QtCore.QRect()

        x0 = int(max(0, (visible.left() - left) / zoom))
        y0 = int(max(0, (visible.top() - top) / zoom))
        x1 = int(min(width, np.ceil((visible.right() - left) / zoom)))
        y1 = int(min(height, np.ceil((visible.bottom() - top) / zoom)))
        return image_rect, QtCore.QRect(x0, y0, max(0, x1 - x0), max(0, y1 - y0))

    def _apply_flip(self, rgb: np.ndarray) -> np.ndarray:
        """
        Mirror the finished image for the flip/flop view.

        Applied to display pixels only, after grade and compare, so it never
        touches what is cached or exported. A contiguous copy is forced because
        a flipped view has a negative stride that QImage cannot wrap.
        """
        if self._flip_h and self._flip_v:
            rgb = rgb[::-1, ::-1]
        elif self._flip_h:
            rgb = rgb[:, ::-1]
        elif self._flip_v:
            rgb = rgb[::-1, :]
        else:
            return rgb
        return np.ascontiguousarray(rgb)

    def set_flip(self, horizontal: Optional[bool] = None, vertical: Optional[bool] = None) -> None:
        if horizontal is not None:
            self._flip_h = bool(horizontal)
        if vertical is not None:
            self._flip_v = bool(vertical)
        self._display_key = None
        self.update()

    @staticmethod
    def to_qimage(rgb: np.ndarray, bgr: bool) -> QtGui.QImage:
        """
        Wrap 8-bit pixels as a QImage with a legal scanline stride.

        Qt requires each row to start on a 32 bit boundary. A 4096 wide plate
        fitted to a window is often an odd number of pixels across, and then
        width * 3 is not a multiple of four: Qt reads every row a few bytes out
        of step, which shows up as horizontal tearing with colour fringes.
        """
        height, width = rgb.shape[:2]
        image_format = QtGui.QImage.Format.Format_BGR888 if bgr else QtGui.QImage.Format.Format_RGB888
        stride = width * 3
        if stride % 4:
            aligned = (stride + 3) & ~3
            padded = np.zeros((height, aligned), dtype=np.uint8)
            padded[:, :stride] = np.ascontiguousarray(rgb).reshape(height, stride)
            return QtGui.QImage(padded.data, width, height, aligned, image_format).copy()
        return QtGui.QImage(np.ascontiguousarray(rgb).data, width, height, stride, image_format).copy()

    def _build_display_image(self, crop: QtCore.QRect, zoom: float) -> Optional[QtGui.QImage]:
        bgr = bool(self.source is not None and getattr(self.source, "bgr", False))

        # Cached frames are already decoded, fitted and quantized: all that is
        # left is the table lookup. Nothing here may touch the source, or the
        # 200 ms decode the cache exists to avoid happens anyway.
        if self._can_use_cache() and self.cache.matches(self.cache_key()):
            cached_index = self.cache.get(self._frame_number)
            if cached_index is not None:
                baked = not isinstance(cached_index, FrameIndex)
                if baked:
                    # Finished display pixels (OCIO or a LUT baked them in).
                    # They are shown as-is; running them through the grade
                    # table would be both wrong and a crash, since an array
                    # has no table index.
                    self._display_from_cache = True
                    return self.to_qimage(self._apply_flip(cached_index), bgr)
                if not self._ocio_should_apply():
                    rgb = self.engine.render(cached_index, self.params, bgr=bgr, flip_alpha=self._flip_alpha)
                    # Compare used to switch the cache off entirely, so a wipe
                    # decoded both sources live on every frame. The A side is
                    # read from the cache and only the blend is done here.
                    if self.compare_mode != "Off":
                        rgb = self._composite_compare(
                            rgb,
                            QtCore.QRect(0, 0, self.source.width, self.source.height),
                            zoom,
                            bgr,
                        )
                    self._display_from_cache = True
                    return self.to_qimage(self._apply_flip(rgb), bgr)

        if crop.width() <= 0 or crop.height() <= 0:
            return None

        # Nothing below this line may decode. The interface thread draws what
        # is already in memory and never waits for a disk read: that single
        # rule is the difference between a viewer that scrubs and one that
        # says Not Responding. The real frame arrives on its own thread and
        # asks for another paint when it does.
        have_frame = self._frame is not None and self._frame_loaded_for == self._frame_number

        # When a cache resolution has been chosen explicitly, the cached frame
        # defines quality at every zoom, so the choice is visible: 960 shows
        # 960-wide pixels, Full res shows the source. In Auto, though, showing
        # the soft cache preview and then swapping to the sharp decode makes
        # the picture visibly pop while zooming. So the preview is only used
        # when the real frame for this exact frame number is not yet in hand;
        # once it is, the code falls through and renders it sharp and stable.
        if self.cache_width_choice != 0 and not have_frame:
            target_width = max(1, int(round(crop.width() * zoom)))
            target_height = max(1, int(round(crop.height() * zoom)))
            preview = self._preview_from_cache(crop, (target_width, target_height), bgr)
            if preview is not None:
                return self.to_qimage(self._apply_flip(preview), bgr)
            # The cache has not reached this frame; fall through to whatever is
            # decoded so the viewer is never blank.

        if not have_frame:
            self.request_frame_async(self._frame_number)
            target_width = max(1, int(round(crop.width() * zoom)))
            target_height = max(1, int(round(crop.height() * zoom)))
            preview = self._preview_from_cache(crop, (target_width, target_height), bgr)
            if preview is not None:
                return self.to_qimage(self._apply_flip(preview), bgr)
            # Nothing to stand in with. Keep whatever is on screen rather than
            # blanking the viewer, and wait for the decode.
            return None

        region = self._frame[crop.y() : crop.y() + crop.height(), crop.x() : crop.x() + crop.width()]

        target_width = max(1, int(round(crop.width() * zoom)))
        target_height = max(1, int(round(crop.height() * zoom)))
        if self._fit:
            fitted = self.fitted_size()
            if fitted[0] > 0:
                target_width, target_height = fitted

        # At 1:1 the pixels are already right; skip the resampler entirely.
        needs_resize = (target_width, target_height) != (region.shape[1], region.shape[0])
        if cv2 is not None and needs_resize:
            if zoom >= 2.0:
                interpolation = cv2.INTER_NEAREST
            elif zoom < 1.0:
                interpolation = cv2.INTER_LINEAR if self.fast_mode else cv2.INTER_AREA
            else:
                interpolation = cv2.INTER_LINEAR
            region = cv2.resize(region, (target_width, target_height), interpolation=interpolation)

        rgb = None
        if self.use_gpu and self.gpu is not None and self.gpu.enabled:
            try:
                rgb = self._render_on_gpu(region, bgr)
            except Exception as error:  # noqa: BLE001
                # One bad shader render must not cost the session. Drop to the
                # CPU and stay there until the checkbox is turned on again.
                self.use_gpu = False
                self.gpuFailed.emit(f"{type(error).__name__}: {error}")
                rgb = None

        if rgb is None:
            if self._ocio_should_apply():
                try:
                    rgb = self._render_through_ocio(region, bgr)
                except Exception as error:  # noqa: BLE001
                    # A malformed LUT or a bad transform must never take the
                    # window down. Fall back to the plain grade and report it
                    # once; the cache bakes the LUT properly on the next fill.
                    self.ocioFailed.emit(f"{type(error).__name__}: {error}")
                    rgb = None
            if rgb is None:
                index = quantize(region)
                rgb = self.engine.render(index, self.params, bgr=bgr, flip_alpha=self._flip_alpha)

        rgb = self._composite_compare(rgb, crop, zoom, bgr)
        return self.to_qimage(self._apply_flip(rgb), bgr)

"""Media source, frame selection and background decoding for ImageCanvas."""

from typing import TYPE_CHECKING, Optional, Tuple

import numpy as np
from PySide6 import QtCore

from reelmark._optional import cv2
from reelmark.color.lut import FrameIndex
from reelmark.color.transfer import GradeParams
from reelmark.media.sources import MediaSource
from reelmark.playback.cache import FrameRequestThread

if TYPE_CHECKING:  # pragma: no cover
    pass


class CanvasSourceMixin:
    """Media source, frame selection and background decoding for ImageCanvas."""

    # -- source and frame -------------------------------------------------
    def set_source(self, source: Optional[MediaSource]) -> None:
        # A decode still in flight belongs to the clip being replaced.
        self.stop_decoding()
        self.source = source
        self._frame = None
        self._display_key = None
        self._center = QtCore.QPointF(0.5, 0.5)
        self._fit = True
        if source is not None:
            self._frame_number = source.first_frame
            self.set_frame(source.first_frame)
        self.update()

    def set_frame(self, number: int) -> bool:
        """
        Move to a frame.

        When the look ahead cache already holds a finished picture for it, the
        source is never touched: decoding a 4K EXR takes 200 ms and the cached
        result is the whole point of having paid that cost once already.
        """
        if self.source is None:
            return False
        number = int(min(max(number, self.source.first_frame), self.source.last_frame))

        if self._can_use_cache() and self.cache.matches(self.cache_key()) and self.cache.has(number):
            self._frame_number = number
            # The decoded frame belongs to whichever frame was last read, and
            # nothing here read one. Anything that needs real pixels calls
            # _ensure_frame and gets them on demand.
            self._frame_loaded_for = None
            self._display_key = None
            self.update()
            return True

        # Cache miss. The frame is fetched on its own thread and the viewer
        # shows whatever it has until it lands. This used to call the decoder
        # right here, which is why scrubbing an uncached sequence froze the
        # window for a whole read per frame no matter what the paint path did.
        self._frame_number = number
        self._display_key = None
        self.request_frame_async(number)
        self.update()
        return True

    def source_is_float(self) -> bool:
        """
        Whether the current source decodes to floating point.

        Asked of the source, never of `self._frame`: playing from the look
        ahead cache never decodes, so the held frame may be None or may belong
        to the clip that was open before this one.
        """
        source = self.source
        if source is None:
            return False
        if getattr(source, "is_float", None) is not None:
            return bool(source.is_float)
        frame = self._frame
        if frame is None:
            return False
        return frame.dtype not in (np.uint8, np.uint16)

    def _ensure_frame(self) -> Optional[np.ndarray]:
        """
        Decode the current frame on demand.

        Playing from cache skips decoding, so the pixel readout and the export
        paths ask for the real data only when something actually needs it.
        """
        if self.source is None:
            return None
        if self._frame is not None and self._frame_loaded_for == self._frame_number:
            return self._frame
        frame = self.source.frame(self._frame_number)
        if frame is not None:
            self._frame = frame
            self._frame_loaded_for = self._frame_number
        return frame

    def request_frame_async(self, number: int) -> bool:
        """
        Ask for a full resolution frame without blocking the window.

        Zooming used to call the decoder straight from paintEvent, so every
        wheel click stopped the interface for a whole 4K read and Windows
        painted the title bar "Not Responding". The paint now draws whatever
        is already to hand and this fills in behind it.

        True means a decode is on its way.
        """
        source = self.source
        if source is None or not getattr(source, "cacheable", False):
            return False
        self._decode_wanted = int(number)
        if self._decode_thread is not None and self._decode_thread.isRunning():
            return True
        thread = FrameRequestThread(source, number, self.cache_size(), self)
        thread.ready.connect(self._on_frame_decoded)
        thread.finished.connect(self._on_decode_finished)
        self._decode_thread = thread
        thread.start()
        return True

    def _on_frame_decoded(self, number: int, frame, index=None) -> None:
        if frame is None or self.source is None:
            return

        # The prepared index goes straight into the cache, so the next paint
        # takes the fast path instead of resizing and quantizing 4K again.
        if index is not None and self.cache_fillable() and self.cache.matches(self.cache_key()):
            self.cache.store(number, index)

        if number != self._frame_number:
            return  # the playhead moved on; this one is no longer wanted
        self._frame = frame
        self._frame_loaded_for = number
        self._display_key = None
        self.update()

    def _on_decode_finished(self) -> None:
        thread = self._decode_thread
        self._decode_thread = None
        if thread is not None and not thread.isRunning():
            thread.deleteLater()
        if (
            self._decode_wanted is not None
            and self._decode_wanted != self._frame_loaded_for
            and self._decode_wanted == self._frame_number
        ):
            self.request_frame_async(self._decode_wanted)

    def stop_decoding(self) -> None:
        """
        Wait for any decode in flight before anything is torn down.

        Qt aborts the process outright if a QThread is destroyed while still
        running, so this is not optional tidiness: without it, quitting during
        a read is a crash.
        """
        thread = self._decode_thread
        self._decode_thread = None
        self._decode_wanted = None
        if thread is not None and thread.isRunning():
            thread.wait(10000)

    def _preview_from_cache(self, crop, target_size, bgr: bool):
        """
        A stand in built from the cached fitted frame while zoomed.

        Soft, because it is being blown up past its own resolution, but it
        appears instantly and is replaced the moment the real decode lands.
        """
        if not self.cache_fillable() or not self.cache.matches(self.cache_key()):
            return None
        cached = self.cache.get(self._frame_number)
        if cached is None or self.source is None:
            return None

        height, width = cached.shape[:2]
        if height < 2 or width < 2:
            return None
        scale_x = width / max(self.source.width, 1)
        scale_y = height / max(self.source.height, 1)
        x0 = int(max(0, crop.x() * scale_x))
        y0 = int(max(0, crop.y() * scale_y))
        x1 = int(min(width, (crop.x() + crop.width()) * scale_x))
        y1 = int(min(height, (crop.y() + crop.height()) * scale_y))
        if x1 - x0 < 2 or y1 - y0 < 2:
            return None

        # With OCIO or a LUT active the cache holds finished display pixels, a
        # plain array, not a FrameIndex to run through the grade table. So the
        # two cases are handled separately: slice the finished pixels directly,
        # or crop the index and render it. This is the exact mismatch that
        # raised 'ndarray has no attribute crop' the moment a LUT was on and
        # anything asked for a zoom preview.
        if isinstance(cached, FrameIndex):
            rgb = self.engine.render(
                cached.crop(y0, y1, x0, x1),
                self.params,
                bgr=bgr,
                flip_alpha=self._flip_alpha,
            )
        else:
            rgb = np.ascontiguousarray(cached[y0:y1, x0:x1])
        if cv2 is not None and (rgb.shape[1], rgb.shape[0]) != tuple(target_size):
            rgb = cv2.resize(rgb, tuple(target_size), interpolation=cv2.INTER_LINEAR)
        return np.ascontiguousarray(rgb)

    @property
    def frame_number(self) -> int:
        return self._frame_number

    @property
    def frame_data(self) -> Optional[np.ndarray]:
        return self._frame

    def annotation_key(self) -> Tuple[str, int]:
        key = self.source.path if self.source is not None else ""
        return (key, self._frame_number)

    def set_params(self, params: GradeParams) -> None:
        # Whether the OCIO/LUT signature changed decides if the cache is now
        # stale. When it is, the frames have to be re-baked with the new LUT;
        # otherwise a grade tweak just rebuilds the 64 KB table and the cache
        # stands. This is what stops a LUT from freezing playback: without the
        # refill, every frame ran the LUT live on the interface thread.
        old_signature = self.ocio_cache_signature()
        self.params = params
        self._display_key = None
        new_signature = self.ocio_cache_signature()
        if new_signature != old_signature:
            self._frame = None
            self._frame_loaded_for = -1
            if not self.cache.matches(self.cache_key()):
                self.cacheStale.emit()
        self.update()

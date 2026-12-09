"""Playback-cache rendering for ImageCanvas (CPU, OCIO and GPU paths)."""

import os
from dataclasses import asdict
from typing import Optional, Tuple

import numpy as np

from reelmark._optional import cv2
from reelmark.color.grade import float_to_display, grade_linear
from reelmark.color.lut import FrameIndex, quantize
from reelmark.color.ocio import OCIO_QUALITY_OFF, ocio_apply_processor, ocio_available, ocio_to_linear_float
from reelmark.gpu.session import uniforms_for


class CanvasCacheMixin:
    """Playback-cache rendering for ImageCanvas (CPU, OCIO and GPU paths)."""

    def cache_size(self) -> Tuple[int, int]:
        """
        Resolution the look ahead cache works at.

        Derived from the clip and the memory budget, and from nothing else.
        It used to follow the fitted size, which meant the window was part of
        the cache key: going full screen crossed a step, the key changed, and
        208 frames of work were thrown away and started again. A review tool
        cannot lose its cache because somebody resized a window.

        The frame on screen is scaled from this at paint time, which costs a
        blit and is free next to a decode.
        """
        source = self.source
        if source is None or source.width <= 0:
            return (0, 0)

        # Asked several times per paint through cache_key. The answer only
        # moves when the clip or the budget does, so it is worked out once.
        signature = (
            source.path,
            source.width,
            source.height,
            source.first_frame,
            source.last_frame,
            self.cache.budget_mb,
            self.cache_width_choice,
        )
        if signature == self._cache_size_signature:
            return self._cache_size_value

        frames = max(1, source.last_frame - source.first_frame + 1)
        budget = (self.cache.budget_mb * 1024.0 * 1024.0) / frames
        aspect = source.height / float(max(source.width, 1))
        # Six bytes a pixel: three channels of quantized half float, which is
        # the worst case the cache stores.
        affordable = int((max(budget, 1.0) / (6.0 * max(aspect, 1e-6))) ** 0.5)
        limit = max(self.CACHE_WIDTH_BUCKETS[0], affordable)

        # Round the wanted size up to a step, so what is cached is never
        # smaller than what is on screen and the picture stays sharp. Only
        # when the budget cannot pay for that does it drop to a step it can.
        # An explicit choice skips the ladder and the budget cap entirely.
        # Asking for full resolution on a long 4K sequence is allowed to cost
        # what it costs; the label says how much and the bar shows how far it
        # got, which is the honest way to let somebody decide.
        if self.cache_width_choice != 0:
            wanted = (
                source.width if self.cache_width_choice < 0 else min(source.width, self.cache_width_choice)
            )
            scale = min(1.0, wanted / float(max(source.width, 1)))
            if scale >= 1.0:
                size = (max(4, source.width) & ~3, max(1, source.height))
            else:
                size = (
                    max(4, int(source.width * scale)) & ~3,
                    max(1, int(source.height * scale)),
                )
            self._cache_size_signature = signature
            self._cache_size_value = size
            return size

        wanted = min(source.width, self.CACHE_MAX_WIDTH)
        chosen = self.CACHE_WIDTH_BUCKETS[-1]
        for bucket in self.CACHE_WIDTH_BUCKETS:
            if bucket >= wanted:
                chosen = bucket
                break

        if chosen > limit:
            chosen = self.CACHE_WIDTH_BUCKETS[0]
            for bucket in self.CACHE_WIDTH_BUCKETS:
                if bucket <= limit:
                    chosen = bucket

        # Expressed as a fraction of the source, not of the fitted size, so a
        # full screen view can never ask the cache to hold more pixels than
        # the plate actually has.
        chosen = min(chosen, max(source.width, self.CACHE_WIDTH_BUCKETS[0]))
        scale = min(1.0, chosen / float(max(source.width, 1)))
        if scale >= 1.0:
            size = (max(4, source.width) & ~3, max(1, source.height))
        else:
            size = (
                max(4, int(source.width * scale)) & ~3,
                max(1, int(source.height * scale)),
            )
        self._cache_size_signature = signature
        self._cache_size_value = size
        return size

    def cache_key(self):
        """
        What the cache depends on.

        Deliberately not the grade. The cache holds decoded, fitted frames
        quantized ready for the lookup table, so changing exposure or the view
        transform only rebuilds a 64 KB table, and every cached frame survives.
        """
        # Keyed on the cache size rather than the widget size: the window
        # settles into its layout after the fill starts, and going full screen
        # must not throw away everything that was already decoded.
        key = (self.source.path if self.source is not None else "",) + self.cache_size()
        signature = self.ocio_cache_signature()
        return key if signature is None else key + signature

    def ocio_cache_signature(self):
        """
        What a cached frame has baked into it once OCIO is on.

        With a view transform active the cache can no longer hold an index
        into the grade table, because OCIO has to run on scene linear values
        before the display transform. So it holds finished display pixels
        instead, and the grade is baked in with them. Moving a slider then
        costs a refill, which is the same trade every review tool makes, and
        it buys scrubbing an ACES view at the speed of a memory read.
        """
        if not self._ocio_should_apply_static():
            return None
        return tuple(sorted(asdict(self.params).items()))

    def cache_fillable(self) -> bool:
        """
        Whether the look ahead cache may run at all.

        Deliberately not tied to the zoom. What is cached is the fitted frame,
        which is just as valid while somebody is zoomed in, and stopping the
        fill on the first wheel click meant coming back to an empty cache.
        """
        return self.cache_enabled and self.source is not None and getattr(self.source, "cacheable", False)

    def _can_use_cache(self) -> bool:
        """Whether a cached frame is the exact picture wanted on screen."""
        return self.cache_fillable() and self._fit

    def fitted_size(self) -> Tuple[int, int]:
        """Display size of the whole frame, rounded so scanlines stay legal."""
        source = self.source
        if source is None:
            return (0, 0)
        zoom = min(self.width() / max(source.width, 1), self.height() / max(source.height, 1))
        width = max(4, int(source.width * zoom)) & ~3
        height = max(1, int(source.height * zoom))
        return (width, height)

    def render_for_cache(self, number: int) -> Optional[FrameIndex]:
        """
        Decode, fit and quantize one frame, from a worker thread.

        What lands in the cache is the expensive part, the decode and the
        resize, quantized ready for the table. The grade itself is a lookup
        applied at paint time, which is why the cache does not care about it.
        """
        source = self.source
        if source is None:
            return None
        frame = source.read_direct(number)
        if frame is None:
            return None

        target = self.cache_size()
        if cv2 is not None and target[0] > 0 and target != (frame.shape[1], frame.shape[0]):
            frame = cv2.resize(frame, target, interpolation=cv2.INTER_AREA)

        if self._ocio_should_apply_static():
            # Finished display pixels, not an index: OCIO has already run.
            bgr = bool(getattr(source, "bgr", False))
            with self._ocio_lock:
                return self._render_through_ocio_static(frame, bgr)

        return quantize(frame)

    def _ocio_should_apply_static(self) -> bool:
        """Cache workers ignore the playing/paused rule: cached frames are stills."""
        if self.ocio is None or not ocio_available():
            return False
        if self.params.ocio_quality == OCIO_QUALITY_OFF:
            return False
        return bool(
            (self.ocio.loaded and self.params.ocio_display and self.params.ocio_view) or self.params.lut_path
        )

    def _render_through_ocio_static(self, frame: np.ndarray, bgr: bool) -> np.ndarray:
        linear = ocio_to_linear_float(frame)
        if bgr:
            linear = np.ascontiguousarray(linear[:, :, ::-1])
        linear = grade_linear(linear, self.params)
        if self.params.lut_path:
            linear = ocio_apply_processor(
                self.ocio.file_processor(self.params.lut_path, not self.params.lut_inverse),
                linear,
            )
        if self.ocio.loaded and self.params.ocio_display and self.params.ocio_view:
            linear = ocio_apply_processor(
                self.ocio.display_processor(
                    self.params.ocio_input, self.params.ocio_display, self.params.ocio_view
                ),
                linear,
            )
        if bgr:
            linear = np.ascontiguousarray(linear[:, :, ::-1])
        return float_to_display(linear, self.params, bgr)

    @staticmethod
    def default_workers() -> int:
        """
        How many frames to decode at once.

        EXR decode and the read that feeds it both release the GIL, so this
        scales until the link or the disk saturates. Four was leaving a 10GbE
        share and most of the cores idle.
        """
        # Capped at eight, and always leaving two cores to the interface and
        # to the on demand decode. Filling faster is worthless if the window
        # it is filling for stops responding while it happens.
        return max(1, min(8, (os.cpu_count() or 4) - 2))

    def start_caching(self, current: int, workers: int = 0) -> None:
        """Fill the cache ahead of the playhead."""
        if not self.cache_fillable() or self.source is None:
            return
        if workers <= 0:
            workers = int(getattr(self.source, "preferred_workers", 0) or 0)
        if workers <= 0:
            workers = self.default_workers()
        self.cache.fill(
            self.render_for_cache,
            self.cache_key(),
            self.source.first_frame,
            self.source.last_frame,
            current,
            workers,
        )

    def _render_on_gpu(self, region: np.ndarray, bgr: bool) -> Optional[np.ndarray]:
        """Grade through the fragment shader. None means fall back to the CPU."""
        source = region
        if bgr:
            source = np.ascontiguousarray(region[:, :, ::-1])
        if source.ndim == 3 and source.shape[2] == 4:
            source = np.ascontiguousarray(source[:, :, :3])
        use_ocio = bool(self._ocio_should_apply() and self.ocio is not None)
        source_is_float = source.dtype not in (np.uint8, np.uint16)
        result = self.gpu.process(
            source,
            uniforms_for(self.params, use_ocio=use_ocio, source_is_float=source_is_float),
        )
        if result is None:
            self.use_gpu = False
            return None
        return np.ascontiguousarray(result[:, :, ::-1]) if bgr else result

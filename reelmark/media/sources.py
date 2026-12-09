"""Media sources (still, sequence, movie) with a small frame cache."""

import os
import threading
from collections import OrderedDict
from typing import List, Optional

import numpy as np

from reelmark._optional import cv2
from reelmark.constants import DEFAULT_FPS
from reelmark.media.readers import describe_depth, ffprobe_stream, read_image, read_with_ffmpeg
from reelmark.media.sequences import sequence_label


class FrameCache:
    """
    LRU cache of decoded frames, bounded by memory rather than frame count.

    A 4K frame is 21 MB, so a fixed count that is comfortable for HD will
    happily allocate a gigabyte at 4K and start thrashing.
    """

    # 192 MB held two 4K float frames, so any scrub outside the look ahead
    # cache thrashed. Enough for a scrub window is what matters; the look
    # ahead cache holds the fitted frames and is budgeted separately.
    DEFAULT_BUDGET_BYTES = 512 * 1024 * 1024

    def __init__(self, capacity: int = 24, budget_bytes: int = DEFAULT_BUDGET_BYTES):
        self.capacity = capacity
        self.budget_bytes = budget_bytes
        self._bytes = 0
        self._store: "OrderedDict[int, np.ndarray]" = OrderedDict()

    def get(self, key: int) -> Optional[np.ndarray]:
        if key in self._store:
            self._store.move_to_end(key)
            return self._store[key]
        return None

    def put(self, key: int, value: np.ndarray) -> None:
        if key in self._store:
            self._bytes -= self._store[key].nbytes
        self._store[key] = value
        self._bytes += value.nbytes
        self._store.move_to_end(key)
        while self._store and (len(self._store) > self.capacity or self._bytes > self.budget_bytes):
            _key, dropped = self._store.popitem(last=False)
            self._bytes -= dropped.nbytes

    def clear(self) -> None:
        self._store.clear()
        self._bytes = 0


class MediaSource:
    """Common interface for anything the player can show."""

    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self.name = os.path.basename(self.path)
        self.first_frame = 0
        self.last_frame = 0
        self.fps = DEFAULT_FPS
        self.width = 0
        self.height = 0
        self.depth = "-"
        self.transfer_hint = ""
        self.kind = "still"
        # Frames from OpenCV arrive as BGR. Movies keep that order all the way
        # to the screen, because Qt can display BGR directly and the
        # conversion costs more than the grade itself at 4K.
        self.bgr = False
        # Whether the decoded pixels are floating point. Held on the source
        # rather than read back off the last decoded frame, because playing
        # from the look ahead cache never decodes anything and the last frame
        # can easily belong to a different clip.
        self.is_float = False
        self._cache = FrameCache()

    # -- frame access -----------------------------------------------------
    @property
    def frame_count(self) -> int:
        return self.last_frame - self.first_frame + 1

    def frame(self, number: int) -> Optional[np.ndarray]:
        number = int(min(max(number, self.first_frame), self.last_frame))
        cached = self._cache.get(number)
        if cached is not None:
            return cached
        image = self._read(number)
        if image is not None:
            self._cache.put(number, image)
        return image

    def _read(self, number: int) -> Optional[np.ndarray]:  # pragma: no cover
        raise NotImplementedError

    def cached_frame(self, number: int) -> Optional[np.ndarray]:
        """
        A frame only if it is already decoded. Never reads from disk.

        Anything on the interface thread asks through this, so that a miss
        costs nothing instead of a full read.
        """
        number = int(min(max(number, self.first_frame), self.last_frame))
        return self._cache.get(number)

    def read_direct(self, number: int) -> Optional[np.ndarray]:
        """
        Read a frame without touching the shared cache.

        Used by the look ahead cache from worker threads. Sources whose
        decoder cannot be shared return None, which disables caching for them.
        """
        return None

    @property
    def cacheable(self) -> bool:
        """Whether background threads may read this source."""
        return False

    @property
    def preferred_workers(self) -> int:
        """
        How many readers this source wants. 0 means let the player decide.

        A file per frame is happy with as many threads as there are cores. A
        movie has one decoder and wants exactly one reader walking it in
        order, because every seek costs more than the frames it skips.
        """
        return 0

    def close(self) -> None:
        self._cache.clear()

    # -- description ------------------------------------------------------
    def suggested_input_transform(self) -> str:
        if self.transfer_hint == "log":
            return "Cineon Log"
        return "Auto"

    def summary(self) -> str:
        return (
            f"{self.width} x {self.height}  ·  {self.depth}  ·  "
            f"{self.frame_count} frames  ·  {self.fps:g} fps"
        )


class StillSource(MediaSource):
    """A single image held on one frame."""

    def __init__(self, path: str):
        super().__init__(path)
        self.kind = "still"
        image, hint = read_image(self.path)
        self.transfer_hint = hint
        self.height, self.width = image.shape[:2]
        self.depth = describe_depth(image)
        self.is_float = image.dtype not in (np.uint8, np.uint16)
        self.first_frame = 1
        self.last_frame = 1
        self._image = image

    def _read(self, number: int) -> Optional[np.ndarray]:
        return self._image

    def read_direct(self, number: int) -> Optional[np.ndarray]:
        return self._image

    @property
    def cacheable(self) -> bool:
        return True


class SequenceSource(MediaSource):
    """A numbered image sequence, indexed by its real frame numbers."""

    def __init__(self, path: str, files: List[str], frames: List[int]):
        super().__init__(path)
        self.kind = "sequence"
        self.files = files
        self.frames = frames
        self._by_frame = dict(zip(frames, files, strict=True))
        self.first_frame = frames[0]
        self.last_frame = frames[-1]
        self.name = sequence_label(path, frames)

        probe, hint = read_image(files[0])
        self.transfer_hint = hint
        self.height, self.width = probe.shape[:2]
        self.depth = describe_depth(probe)
        self.is_float = probe.dtype not in (np.uint8, np.uint16)
        self._cache = FrameCache(capacity=32)
        self._cache.put(self.first_frame, probe)

    def _read(self, number: int) -> Optional[np.ndarray]:
        return self.read_direct(number)

    def read_direct(self, number: int) -> Optional[np.ndarray]:
        """Each frame is its own file, so this is safe from any thread."""
        path = self._by_frame.get(number)
        if path is None:
            return None
        try:
            image, _hint = read_image(path)
            return image
        except Exception:  # noqa: BLE001
            return None

    @property
    def cacheable(self) -> bool:
        return True


class MovieSource(MediaSource):
    """
    A movie file, read through OpenCV.

    Decoding dominates playback cost, so this opens the file with hardware
    acceleration when the platform offers it (NVDEC, D3D11VA, VideoToolbox or
    VAAPI) and lets the decoder use every core. Frames stay in BGR, which is
    what OpenCV produces and what Qt can display without a conversion.
    """

    HW_ACCELERATION = True
    DECODER_THREADS = 0  # 0 lets ffmpeg choose

    def __init__(self, path: str, hardware: bool = True):
        super().__init__(path)
        self.kind = "movie"
        self.bgr = True
        self._capture = None
        self._next_expected = -1
        self.acceleration = "software"

        # A second decoder, used only by the look ahead cache. Sharing the
        # viewer's capture between threads corrupts its position and then the
        # decoder itself, which is why movies were never cached at all.
        self._cache_capture = None
        self._cache_lock = threading.Lock()
        self._cache_next = -1
        self._cache_failed = False

        probe = ffprobe_stream(self.path) or {}
        if cv2 is not None:
            capture = self._open_capture(hardware)
            if capture is not None and capture.isOpened():
                self._capture = capture
                self.width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)) or probe.get("width", 0)
                self.height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)) or probe.get("height", 0)
                fps = capture.get(cv2.CAP_PROP_FPS)
                self.fps = fps if fps and fps > 0.1 else probe.get("fps", DEFAULT_FPS)
                count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
                if count <= 0:
                    count = probe.get("frames", 0)
                self.first_frame = 1
                self.last_frame = max(1, count)

        if self._capture is None:
            if not probe:
                raise IOError(f"Could not open movie {self.name}")
            self.width = probe["width"]
            self.height = probe["height"]
            self.fps = probe["fps"]
            self.first_frame = 1
            self.last_frame = max(1, probe.get("frames", 1))

        self.depth = "8 bit"
        self.transfer_hint = ""
        self._cache = FrameCache(capacity=64)

    def _open_capture(self, hardware: bool):
        """Try hardware decoding first, then fall back to threaded software."""
        previous = os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
        threads = self.DECODER_THREADS or os.cpu_count() or 4
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = f"threads;{threads}"
        try:
            if hardware and self.HW_ACCELERATION:
                try:
                    capture = cv2.VideoCapture(
                        self.path,
                        cv2.CAP_FFMPEG,
                        [
                            cv2.CAP_PROP_HW_ACCELERATION,
                            cv2.VIDEO_ACCELERATION_ANY,
                            cv2.CAP_PROP_HW_DEVICE,
                            -1,
                        ],
                    )
                    if capture is not None and capture.isOpened():
                        ok, _probe_frame = capture.read()
                        if ok:
                            capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            self.acceleration = "hardware"
                            return capture
                        capture.release()
                except Exception:  # noqa: BLE001
                    pass

            capture = cv2.VideoCapture(self.path, cv2.CAP_FFMPEG)
            self.acceleration = f"software ({threads} threads)"
            return capture
        finally:
            if previous is None:
                os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)
            else:
                os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = previous

    def _read(self, number: int) -> Optional[np.ndarray]:
        index = number - self.first_frame
        if self._capture is not None:
            if index != self._next_expected:
                self._capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = self._capture.read()
            if ok and frame is not None:
                self._next_expected = index + 1
                return frame  # BGR, handed to the display without a copy
            self._next_expected = -1
        fallback = read_with_ffmpeg(self.path, index)
        if fallback is not None:
            return fallback[:, :, ::-1] if self.bgr else fallback
        return None

    @property
    def cacheable(self) -> bool:
        """Movies are cached too, through the decoder opened just for it."""
        return cv2 is not None and self._capture is not None

    @property
    def preferred_workers(self) -> int:
        """One. A second reader on the same file only causes seeks."""
        return 1

    def read_direct(self, number: int) -> Optional[np.ndarray]:
        """
        Read a frame for the look ahead cache, off a decoder of its own.

        The cache fills in playback order, so this seeks once at the start and
        then reads straight through: the whole pass is one sequential decode,
        which is the only way a movie decoder is fast.
        """
        if cv2 is None:
            return None
        index = number - self.first_frame
        with self._cache_lock:
            if self._cache_capture is None:
                if self._cache_failed:
                    return None
                # Opening the second decoder must not relabel the source.
                acceleration = self.acceleration
                capture = self._open_capture(acceleration.startswith("hardware"))
                self.acceleration = acceleration
                if capture is None or not capture.isOpened():
                    self._cache_failed = True
                    return None
                self._cache_capture = capture
                self._cache_next = -1

            capture = self._cache_capture
            if index != self._cache_next:
                capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if not ok or frame is None:
                self._cache_next = -1
                return None
            self._cache_next = index + 1
            return frame  # BGR, same as the viewer path expects

    def summary(self) -> str:
        return f"{super().summary()}  ·  {self.acceleration} decode"

    def close(self) -> None:
        super().close()
        with self._cache_lock:
            self._cache_failed = True
            if self._cache_capture is not None:
                self._cache_capture.release()
                self._cache_capture = None
        if self._capture is not None:
            self._capture.release()
            self._capture = None

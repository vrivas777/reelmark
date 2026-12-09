"""Look-ahead playback cache filled by background worker threads."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional, Tuple

import numpy as np
from PySide6 import QtCore

from reelmark._optional import cv2
from reelmark.color.lut import quantize
from reelmark.media.readers import default_cache_budget_mb


def lower_current_thread_priority() -> None:
    """
    Drop the calling thread below normal, where the platform allows it.

    Qt's setPriority only governs the QThread itself. The decoding actually
    happens in a plain thread pool underneath it, and those threads inherit
    normal priority, so the interface ends up fighting them for the processor.
    Measured on a single core box: the grade pass went from 19 ms on its own
    to 1016 ms with two decoders running beside it, and to 1962 ms with eight.
    """
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        THREAD_PRIORITY_BELOW_NORMAL = -1
        handle = ctypes.windll.kernel32.GetCurrentThread()
        ctypes.windll.kernel32.SetThreadPriority(handle, THREAD_PRIORITY_BELOW_NORMAL)
    except Exception:  # noqa: BLE001 - priority is an optimisation, not a need
        pass


class _FillThread(QtCore.QThread):
    """Walks the frame range, rendering into the cache until told to stop."""

    def __init__(self, cache: "PlaybackCache", order: List[int], workers: int, parent=None):
        super().__init__(parent)
        self._cache = cache
        self._order = order
        self._workers = max(1, workers)
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        # The cache is background work by definition. Without this the fill
        # threads compete with the interface for the interpreter lock and the
        # window goes unresponsive while the bar is filling, even though no
        # decoding is happening on the interface thread at all.
        self.setPriority(QtCore.QThread.Priority.LowestPriority)
        generation = self._cache.generation
        render = self._cache.render

        lowered = set()

        def work(frame: int) -> None:
            # Each pool thread drops itself the first time it is used, so the
            # interface always wins the processor over the fill.
            identity = threading.get_ident()
            if identity not in lowered:
                lowered.add(identity)
                lower_current_thread_priority()
            if self._stop.is_set() or generation != self._cache.generation:
                return
            if self._cache.has(frame):
                return
            try:
                image = render(frame)
                if image is None or self._stop.is_set():
                    return
                if generation == self._cache.generation:
                    self._cache.store(frame, image)
            except Exception as error:  # noqa: BLE001
                # Report the first failure rather than filling nothing quietly.
                self._cache.report_failure(error)

        pool = ThreadPoolExecutor(max_workers=self._workers)
        try:
            futures = [pool.submit(work, frame) for frame in self._order]
            for future in futures:
                if self._stop.is_set():
                    break
                try:
                    future.result()
                except Exception:  # noqa: BLE001
                    continue
        except Exception:  # noqa: BLE001
            pass
        finally:
            # Queued work is dropped immediately; frames already being decoded
            # are allowed to finish rather than being abandoned mid read.
            try:
                pool.shutdown(wait=True, cancel_futures=True)
            except TypeError:  # pragma: no cover - older Python
                pool.shutdown(wait=True)


class FrameRequestThread(QtCore.QThread):
    """
    One frame, decoded and prepared for display, off the interface thread.

    It does not stop at the decode. Resizing a 4K plate and quantizing it for
    the grade table is another eighty milliseconds of work, and doing that
    when the frame arrived left the interface stalling exactly as badly as the
    decode used to. The thread hands back both the full resolution frame, for
    the pixel readout and exports, and the fitted index the viewer draws.
    """

    ready = QtCore.Signal(int, object, object)

    def __init__(self, source, number: int, target, parent=None):
        super().__init__(parent)
        self._source = source
        self._number = int(number)
        self._target = target

    def run(self) -> None:
        self.setPriority(QtCore.QThread.Priority.HighPriority)
        frame = None
        index = None
        try:
            frame = self._source.read_direct(self._number)
            if frame is not None:
                prepared = frame
                target = self._target
                if (
                    cv2 is not None
                    and target
                    and target[0] > 0
                    and target != (frame.shape[1], frame.shape[0])
                ):
                    prepared = cv2.resize(frame, target, interpolation=cv2.INTER_AREA)
                index = quantize(prepared)
        except Exception:  # noqa: BLE001 - a failed read just means no picture
            frame = None
            index = None
        self.ready.emit(self._number, frame, index)


class PlaybackCache(QtCore.QObject):
    """Display ready frames held in memory, filled ahead of the playhead."""

    progress = QtCore.Signal(int, int)  # frames cached, frames wanted

    DEFAULT_BUDGET_MB = default_cache_budget_mb()
    PROGRESS_INTERVAL_MS = 100

    def __init__(self, parent=None):
        super().__init__(parent)
        self.render: Optional[Callable[[int], Optional[np.ndarray]]] = None
        self.generation = 0
        self.enabled = False
        self.budget_mb = self.DEFAULT_BUDGET_MB

        self._frames = {}
        self._lock = threading.Lock()
        self._bytes = 0
        self._wanted = 0
        self.last_error = ""
        self._thread: Optional[_FillThread] = None
        self._retired: List[_FillThread] = []
        self._key = None
        self._full = False

        # Progress used to be emitted once per stored frame, from the decode
        # threads. Each one crossed to the interface thread, sorted every key
        # in the cache under the same lock the decoders were waiting on, and
        # repainted the timeline. Filling 208 frames meant 208 of those. The
        # ticker coalesces the whole thing into ten updates a second, taken on
        # the interface thread where the repaint has to happen anyway.
        self._dirty = False
        self._ticker = QtCore.QTimer(self)
        self._ticker.setInterval(self.PROGRESS_INTERVAL_MS)
        self._ticker.timeout.connect(self._tick)

    # -- state ------------------------------------------------------------
    def report_failure(self, error: Exception) -> None:
        message = f"{type(error).__name__}: {error}"
        if message != self.last_error:
            self.last_error = message
            print(f"[Reelmark] cache fill failed: {message}", flush=True)

    def has(self, frame: int) -> bool:
        with self._lock:
            return frame in self._frames

    def get(self, frame: int) -> Optional[np.ndarray]:
        with self._lock:
            return self._frames.get(frame)

    def store(self, frame: int, image: np.ndarray) -> None:
        with self._lock:
            if frame in self._frames:
                return
            if self._bytes + image.nbytes > self.budget_mb * 1024 * 1024:
                self._full = True
                return
            self._frames[frame] = image
            self._bytes += image.nbytes
        # A plain attribute write, so the decode threads never touch a signal,
        # a sort or the interface. The ticker picks this up.
        self._dirty = True

    @property
    def full(self) -> bool:
        return self._full

    def cached_frames(self) -> List[int]:
        with self._lock:
            return sorted(self._frames.keys())

    def cached_runs(self) -> List[Tuple[int, int]]:
        """
        Cached frames collapsed into contiguous spans.

        The timeline draws runs, not frames, so the collapse happens once per
        ticker rather than once per repaint.
        """
        with self._lock:
            frames = sorted(self._frames.keys())
        if not frames:
            return []
        runs = []
        start = previous = frames[0]
        for frame in frames[1:]:
            if frame == previous + 1:
                previous = frame
                continue
            runs.append((start, previous))
            start = previous = frame
        runs.append((start, previous))
        return runs

    def _tick(self) -> None:
        """Emit coalesced progress on the interface thread."""
        if not self._dirty:
            if self._thread is None or not self._thread.isRunning():
                self._ticker.stop()
            return
        self._dirty = False
        self.progress.emit(self.count, self._wanted)

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._frames)

    @property
    def megabytes(self) -> float:
        with self._lock:
            return self._bytes / (1024.0 * 1024.0)

    # -- control ----------------------------------------------------------
    def invalidate(self) -> None:
        """Drop everything; the grade or the view no longer matches."""
        self.stop()
        self.generation += 1
        with self._lock:
            self._frames.clear()
            self._bytes = 0
        self._full = False
        self._dirty = False
        self.progress.emit(0, self._wanted)

    def matches(self, key) -> bool:
        return key == self._key

    def fill(
        self,
        render: Callable[[int], Optional[np.ndarray]],
        key,
        first: int,
        last: int,
        current: int,
        workers: int = 4,
    ) -> None:
        """
        Start filling from `current` forward, wrapping to the start.

        A different key means the picture would come out different, so the
        cache is emptied first.
        """
        if key != self._key:
            self.invalidate()
            self._key = key
        else:
            self.stop()

        self.render = render
        span = list(range(current, last + 1)) + list(range(first, current))
        self._wanted = len(span)

        remaining = [frame for frame in span if not self.has(frame)]
        if not remaining:
            self.progress.emit(self.count, self._wanted)
            return

        self._thread = _FillThread(self, remaining, workers)
        # One last update after the fill drains, so the bar always finishes.
        self._thread.finished.connect(self._on_fill_finished)
        self._thread.start()
        self._dirty = True
        self._ticker.start()

    def _on_fill_finished(self) -> None:
        """
        Final update when a fill drains.

        A retired thread can finish long after a newer fill has started, so
        the ticker is only stopped when nothing is actually running.
        """
        if self._thread is not None and self._thread.isRunning():
            return
        self._dirty = False
        self._ticker.stop()
        self.progress.emit(self.count, self._wanted)

    def stop(self) -> None:
        """
        Ask the fill thread to finish.

        A thread that is still inside a slow decode is parked rather than
        dropped: destroying a running QThread aborts the process, and a 4K EXR
        read can easily outlast any reasonable wait.
        """
        thread = self._thread
        self._thread = None
        if thread is None:
            return
        thread.stop()
        # Never wait here: this runs on the interface thread, and a 4K EXR
        # decode already in flight would freeze the window while it finishes.
        self._retired.append(thread)
        self._prune_retired()

    def _prune_retired(self) -> None:
        """Drop references to threads that have finished on their own."""
        self._retired = [thread for thread in self._retired if thread.isRunning()]

    def shutdown(self) -> None:
        """Wait properly on the way out; nothing may outlive the application."""
        self._ticker.stop()
        self.stop()
        for thread in self._retired:
            thread.stop()
            thread.wait(30000)
        self._retired = []
        with self._lock:
            self._frames.clear()
            self._bytes = 0

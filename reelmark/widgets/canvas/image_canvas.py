"""The main viewer canvas: shows the graded frame and hosts annotations."""

import threading
from typing import Optional, Tuple

import numpy as np
from PySide6 import QtCore, QtGui

from reelmark.annotations.store import AnnotationStore
from reelmark.color.grade import GradeEngine
from reelmark.color.ocio import OcioManager
from reelmark.color.transfer import GradeParams
from reelmark.gpu.session import GpuSession
from reelmark.media.sources import MediaSource
from reelmark.playback.cache import FrameRequestThread, PlaybackCache
from reelmark.theme import COLOR_VIEWER_BG
from reelmark.widgets.canvas.cache_mixin import CanvasCacheMixin
from reelmark.widgets.canvas.compare_mixin import CanvasCompareMixin
from reelmark.widgets.canvas.input_mixin import CanvasInputMixin
from reelmark.widgets.canvas.source_mixin import CanvasSourceMixin
from reelmark.widgets.canvas.view_mixin import CanvasViewMixin
from reelmark.widgets.draw_surface import DrawSurface


class ImageCanvas(
    CanvasSourceMixin, CanvasViewMixin, CanvasCacheMixin, CanvasCompareMixin, CanvasInputMixin, DrawSurface
):
    """Displays the graded frame and hosts annotations drawn over it."""

    pixelHovered = QtCore.Signal(int, int, tuple)
    zoomChanged = QtCore.Signal(float)
    viewChanged = QtCore.Signal()
    wipeMoved = QtCore.Signal(float)
    cacheStale = QtCore.Signal()
    gpuFailed = QtCore.Signal(str)
    ocioFailed = QtCore.Signal(str)

    MIN_ZOOM = 0.02
    MAX_ZOOM = 32.0

    def __init__(self, store: AnnotationStore, parent=None):
        super().__init__(store, parent)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(COLOR_VIEWER_BG))
        self.setPalette(palette)
        self.setMinimumSize(320, 200)

        self.source: Optional[MediaSource] = None
        self.params = GradeParams()
        self.engine = GradeEngine()
        self.ocio: Optional["OcioManager"] = None

        self._frame_number = 1
        self._frame: Optional[np.ndarray] = None
        self._frame_loaded_for = -1
        self._last_paint_error = ""
        self._display_image: Optional[QtGui.QImage] = None
        self._display_key = None
        self._display_ready = False
        self._display_from_cache = False
        self._display_crop = QtCore.QRect()
        self._display_zoom = 1.0
        self._prepare_error: Optional[Exception] = None
        self._image_rect = QtCore.QRectF()
        # OCIO processors are built lazily; building one from several cache
        # workers at once is not safe, so creation is serialised.
        self._ocio_lock = threading.Lock()
        self._decode_thread: Optional[FrameRequestThread] = None
        self._decode_wanted: Optional[int] = None
        self._cache_size_signature = None
        self._cache_size_value: Tuple[int, int] = (0, 0)
        # 0 means decide from the budget. Anything else is a width in pixels,
        # and -1 asks for the source resolution whatever it costs.
        self.cache_width_choice = 0

        self._zoom = 1.0
        self._fit = True
        self._center = QtCore.QPointF(0.5, 0.5)  # view centre in image space
        self._flip_h = False  # mirror left/right
        self._flip_v = False  # mirror top/bottom
        self._flip_alpha = False  # invert the alpha channel view
        self.show_checker = False  # checkerboard behind transparent areas
        self.show_safe_area = False  # action/title safe guides
        self.show_letterbox = False  # letterbox mask
        self.letterbox_ratio = 2.39  # target aspect for the mask

        self._panning = False
        self._pan_origin = QtCore.QPointF()
        self._space_held = False
        self.show_hud = True

        # A/B compare against a second source.
        self.compare_mode = "Off"  # Off, Wipe, Difference, B only
        self.compare_source: Optional[MediaSource] = None
        self.compare_cache: Optional["PlaybackCache"] = None
        self.compare_params = GradeParams()
        self.grading_b = False  # colour panel edits the B source when True
        self.compare_offset = 0
        self.wipe_position = 0.5
        self.wipe_vertical = True
        self._dragging_wipe = False

        # GPU shader backend; None until someone asks for it.
        self.gpu: Optional[GpuSession] = None
        self.use_gpu = False

        # Look ahead cache of finished frames, for real time sequence review.
        self.cache = PlaybackCache(self)
        self.cache_enabled = False

        # While playing, resampling quality is traded for speed: INTER_AREA
        # costs 35 ms on a 4K frame where INTER_LINEAR costs 4.6 ms.
        self.fast_mode = False

    # Cache resolutions. Snapping to a ladder means nudging the window, or
    # going full screen, does not automatically throw the cache away.
    CACHE_WIDTH_BUCKETS = (640, 960, 1280, 1600, 1920, 2560)

    # Every paint runs the grade table over the cached frame on the interface
    # thread, so its size is a per frame cost, not just memory. 2560 covers a
    # 4K display at fit with room to spare and keeps that pass under a
    # millisecond or two; the full resolution frame is still what the pixel
    # readout and every export use.
    # Measured: the table pass costs about 9 ms per megapixel, so 2560 wide
    # was 31 ms of interface time on every rebuilt frame against 18 ms at
    # 1920. 1920 still fills a 4K display at fit without visible softening,
    # and the full resolution frame is what the readout and exports use.
    CACHE_MAX_WIDTH = 1920


SKETCH_SOURCE_KEY = "sketch"


PAGE_ASPECT = 16.0 / 9.0


EXPORT_WIDTH = 1920

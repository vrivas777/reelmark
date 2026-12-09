"""OpenColorIO integration: configs, displays, views and LUT files."""

import os
from typing import List, Tuple

import numpy as np

from reelmark.media.factory import ocio

OCIO_QUALITY_OFF = "Off"


OCIO_QUALITY_ON_PAUSE = "Stills only"


OCIO_QUALITY_ALWAYS = "Always (slow)"


OCIO_QUALITY_MODES = [OCIO_QUALITY_OFF, OCIO_QUALITY_ON_PAUSE, OCIO_QUALITY_ALWAYS]


LUT_EXTENSIONS = [".cube", ".3dl", ".csp", ".spi1d", ".spi3d", ".spimtx", ".lut", ".clf", ".ctf"]


def ocio_available() -> bool:
    """True when PyOpenColorIO is installed."""
    return ocio is not None


def ocio_version() -> str:
    if ocio is None:
        return "not installed"
    try:
        return str(ocio.GetVersion())
    except Exception:  # noqa: BLE001
        return "unknown"


def ocio_lut_file_filter() -> str:
    patterns = " ".join(f"*{extension}" for extension in LUT_EXTENSIONS)
    return f"LUT and transform files ({patterns});;All files (*)"


class OcioManager:
    """Holds the active config and builds processors from it."""

    def __init__(self):
        self.config = None
        self.config_path = ""
        self._cache = {}

    # -- loading ----------------------------------------------------------
    def load_config(self, path: str) -> Tuple[bool, str]:
        """Load a config from disk. Returns (ok, message)."""
        if ocio is None:
            return False, "PyOpenColorIO is not installed (pip install opencolorio)."
        if not path or not os.path.exists(path):
            return False, f"Config not found: {path}"
        try:
            config = ocio.Config.CreateFromFile(path)
            config.validate()
        except Exception as error:  # noqa: BLE001
            return False, f"Could not load the config:\n{error}"
        self.config = config
        self.config_path = path
        self._cache.clear()
        return True, f"Loaded {os.path.basename(path)}"

    def load_from_environment(self) -> Tuple[bool, str]:
        """Load whatever $OCIO points at, which is how studios wire this up."""
        path = os.environ.get("OCIO", "")
        if not path:
            return False, "The OCIO environment variable is not set."
        return self.load_config(path)

    @property
    def loaded(self) -> bool:
        return self.config is not None

    @property
    def name(self) -> str:
        if not self.loaded:
            return ""
        try:
            return self.config.getName() or os.path.basename(self.config_path)
        except Exception:  # noqa: BLE001
            return os.path.basename(self.config_path)

    # -- listing ----------------------------------------------------------
    def colorspaces(self) -> List[str]:
        if not self.loaded:
            return []
        return [space.getName() for space in self.config.getColorSpaces()]

    def displays(self) -> List[str]:
        return list(self.config.getDisplays()) if self.loaded else []

    def views(self, display: str) -> List[str]:
        if not self.loaded or not display:
            return []
        return list(self.config.getViews(display))

    def looks(self) -> List[str]:
        if not self.loaded:
            return []
        return [look.getName() for look in self.config.getLooks()]

    def default_input(self) -> str:
        """The scene_linear role, which is what a comp normally hands over."""
        if not self.loaded:
            return ""
        try:
            name = self.config.getCanonicalName("scene_linear")
            if name:
                return name
        except Exception:  # noqa: BLE001
            pass
        spaces = self.colorspaces()
        return spaces[0] if spaces else ""

    def default_display(self) -> str:
        return self.config.getDefaultDisplay() if self.loaded else ""

    def default_view(self, display: str) -> str:
        if not self.loaded or not display:
            return ""
        return self.config.getDefaultView(display)

    # -- processors -------------------------------------------------------
    def display_processor(self, input_space: str, display: str, view: str):
        """CPU processor for input colourspace to display and view."""
        if not self.loaded or not input_space or not display or not view:
            return None
        key = ("display", input_space, display, view)
        if key in self._cache:
            return self._cache[key]
        try:
            processor = self.config.getProcessor(input_space, display, view, ocio.TRANSFORM_DIR_FORWARD)
            cpu = processor.getDefaultCPUProcessor()
        except Exception:  # noqa: BLE001
            return None
        self._cache[key] = cpu
        return cpu

    def file_processor(self, path: str, direction_forward: bool = True):
        """CPU processor for a standalone LUT file."""
        if ocio is None or not path or not os.path.exists(path):
            return None
        key = ("file", path, direction_forward)
        if key in self._cache:
            return self._cache[key]
        try:
            transform = ocio.FileTransform(
                src=path,
                interpolation=ocio.INTERP_BEST,
                direction=ocio.TRANSFORM_DIR_FORWARD if direction_forward else ocio.TRANSFORM_DIR_INVERSE,
            )
            config = self.config if self.loaded else ocio.Config.CreateRaw()
            cpu = config.getProcessor(transform).getDefaultCPUProcessor()
        except Exception:  # noqa: BLE001
            return None
        self._cache[key] = cpu
        return cpu

    def shader_text(self, input_space: str, display: str, view: str) -> str:
        """
        GLSL for the viewing transform, ready for a future GPU viewport.

        Kept here so the shader path has a tested source of truth to build on.
        """
        if not self.loaded:
            return ""
        try:
            processor = self.config.getProcessor(input_space, display, view, ocio.TRANSFORM_DIR_FORWARD)
            gpu = processor.getDefaultGPUProcessor()
            description = ocio.GpuShaderDesc.CreateShaderDesc(language=ocio.GPU_LANGUAGE_GLSL_1_3)
            gpu.extractGpuShaderInfo(description)
            return description.getShaderText()
        except Exception:  # noqa: BLE001
            return ""


def ocio_apply_processor(processor, image: np.ndarray, bgr: bool = False) -> np.ndarray:
    """
    Run an OCIO CPU processor over a float32 image.

    The array is modified in place by OCIO, so a contiguous copy is made first.
    BGR frames are swapped for the duration, since OCIO always expects RGB.
    """
    if processor is None or image is None:
        return image
    data = np.ascontiguousarray(image, dtype=np.float32)
    if bgr:
        data = np.ascontiguousarray(data[:, :, ::-1])
    height, width = data.shape[:2]
    try:
        description = ocio.PackedImageDesc(data, width, height, 3)
        processor.apply(description)
    except Exception:  # noqa: BLE001
        return image
    if bgr:
        data = np.ascontiguousarray(data[:, :, ::-1])
    return data


def ocio_to_linear_float(frame: np.ndarray) -> np.ndarray:
    """Normalise any supported frame to float32 in scene units."""
    if frame.dtype == np.uint8:
        return frame.astype(np.float32) / np.float32(255.0)
    if frame.dtype == np.uint16:
        return frame.astype(np.float32) / np.float32(65535.0)
    return np.ascontiguousarray(frame, dtype=np.float32)

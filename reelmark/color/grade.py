"""Applies the viewer grade (exposure, lift, gamma, gain, saturation) on the CPU."""

import os
from typing import Dict, Optional, Tuple

import numpy as np

from reelmark._optional import cv2
from reelmark.color.lut import FrameIndex, build_lut, saturation_matrix
from reelmark.color.transfer import GradeParams, apply_display_transform, apply_input_transform
from reelmark.constants import CONTRAST_PIVOT, LUMA_COEFFICIENTS

# Reused between frames so the table pass does not allocate a new buffer every
# paint. Allocation of a several megabyte array is not free, and this runs on
# the interface thread.
_LUT_SCRATCH: Dict[tuple, np.ndarray] = {}


def apply_lut(index: FrameIndex, lut: np.ndarray) -> np.ndarray:
    """Map indices through the compiled table, giving 8-bit RGB."""
    if index.mode == "uint8" and cv2 is not None and lut.size == 256:
        return cv2.LUT(index.data, lut)

    data = index.data
    key = (data.shape, data.dtype.str)
    out = _LUT_SCRATCH.get(key)
    if out is None or out.shape != data.shape:
        out = np.empty(data.shape, dtype=np.uint8)
        _LUT_SCRATCH.clear()
        _LUT_SCRATCH[key] = out
    return np.take(lut, data, out=out)


def apply_saturation(rgb: np.ndarray, saturation: float, bgr: bool = False) -> np.ndarray:
    """Apply the saturation matrix to an 8-bit image."""
    if abs(saturation - 1.0) < 1e-6:
        return rgb
    matrix = saturation_matrix(saturation, bgr)
    if cv2 is not None:
        return cv2.transform(rgb, matrix)
    flat = rgb.reshape(-1, 3).astype(np.float32) @ matrix.T
    return np.clip(flat, 0, 255).astype(np.uint8).reshape(rgb.shape)


def apply_channel_view(
    rgb: np.ndarray,
    channel: str,
    alpha=None,
    bgr: bool = False,
    flip_alpha: bool = False,
) -> np.ndarray:
    """Isolate a single channel, alpha, or luminance."""
    if channel in ("RGB", "", None):
        return rgb
    if channel == "Alpha":
        if alpha is None:
            # No alpha channel in the source. A flat white frame tells the
            # reviewer nothing, so fall back to showing luminance as a stand
            # in: an RGB-only render still has meaningful greyscale structure
            # to look at, and inverting it visibly flips black and white the
            # way a real matte would.
            red, green, blue = LUMA_COEFFICIENTS[::-1] if bgr else LUMA_COEFFICIENTS
            gray = (
                rgb[:, :, 0].astype(np.float32) * red
                + rgb[:, :, 1].astype(np.float32) * green
                + rgb[:, :, 2].astype(np.float32) * blue
            )
            gray = np.clip(gray, 0, 255).astype(np.uint8)
            if flip_alpha:
                gray = 255 - gray
            return np.repeat(gray[:, :, None], 3, axis=2)
        if alpha.dtype == np.uint8:
            gray = alpha
        elif alpha.dtype == np.uint16:
            gray = (alpha >> 8).astype(np.uint8)
        else:
            gray = np.clip(np.asarray(alpha, np.float32) * 255.0, 0, 255).astype(np.uint8)
        if flip_alpha:
            gray = 255 - gray
        return np.repeat(gray[:, :, None], 3, axis=2)
    if channel == "Luminance":
        red, green, blue = LUMA_COEFFICIENTS[::-1] if bgr else LUMA_COEFFICIENTS
        gray = (
            rgb[:, :, 0].astype(np.float32) * red
            + rgb[:, :, 1].astype(np.float32) * green
            + rgb[:, :, 2].astype(np.float32) * blue
        )
        gray = np.clip(gray, 0, 255).astype(np.uint8)
        return np.repeat(gray[:, :, None], 3, axis=2)
    lookup = {"Red": 2, "Green": 1, "Blue": 0} if bgr else {"Red": 0, "Green": 1, "Blue": 2}
    if channel in lookup:
        gray = rgb[:, :, lookup[channel]]
        return np.repeat(gray[:, :, None], 3, axis=2)
    return rgb


class GradeEngine:
    """Caches the compiled table between frames and parameter changes."""

    def __init__(self):
        self._lut: Optional[np.ndarray] = None
        self._key: Optional[tuple] = None

    def lut_for(self, params: GradeParams, index: FrameIndex) -> np.ndarray:
        source_is_float = index.mode == "float"
        key = params.lut_key(source_is_float, index.lut_size)
        if key != self._key or self._lut is None:
            self._lut = build_lut(params, source_is_float, index.lut_size)
            self._key = key
        return self._lut

    def render(
        self, index: FrameIndex, params: GradeParams, bgr: bool = False, flip_alpha: bool = False
    ) -> np.ndarray:
        """Produce the display-ready 8-bit image for a quantized frame."""
        lut = self.lut_for(params, index)
        rgb = apply_lut(index, lut)
        rgb = apply_saturation(rgb, params.saturation, bgr)
        rgb = apply_channel_view(rgb, params.channel, index.alpha, bgr, flip_alpha)
        return np.ascontiguousarray(rgb)


def sample_pixel(frame: np.ndarray, x: int, y: int) -> Tuple[float, float, float]:
    """Raw file values under the cursor, for the pixel readout."""
    if frame is None:
        return (0.0, 0.0, 0.0)
    height, width = frame.shape[:2]
    if not (0 <= x < width and 0 <= y < height):
        return (0.0, 0.0, 0.0)
    pixel = frame[y, x]
    if np.ndim(pixel) == 0:
        pixel = np.repeat(pixel, 3)
    values = np.asarray(pixel, dtype=np.float64)[:3]
    if frame.dtype == np.uint8:
        values = values / 255.0
    elif frame.dtype == np.uint16:
        values = values / 65535.0
    return tuple(float(v) for v in values)


def render_exact(frame: np.ndarray, params: GradeParams, bgr: bool = False) -> np.ndarray:
    """
    Full precision reference render, without the lookup table.

    Slower than `GradeEngine.render`, so it is reserved for exporting frames
    and for validating the table path.
    """
    if frame.ndim == 3 and frame.shape[2] == 4:
        alpha = frame[:, :, 3]
        rgb = frame[:, :, :3]
    else:
        alpha = None
        rgb = frame if frame.ndim == 3 else np.repeat(frame[:, :, None], 3, axis=2)

    source_is_float = rgb.dtype not in (np.uint8, np.uint16)
    x = np.asarray(rgb, dtype=np.float32)
    if rgb.dtype == np.uint8:
        x = x / 255.0
    elif rgb.dtype == np.uint16:
        x = x / 65535.0

    errstate = np.errstate(over="ignore", invalid="ignore", divide="ignore")
    errstate.__enter__()
    x = apply_input_transform(x, params.input_transform, source_is_float)
    x = x * np.float32(2.0**params.exposure)
    x = x * np.float32(params.gain) + np.float32(params.lift)
    x = np.maximum(x, 0.0)
    if abs(params.contrast - 1.0) > 1e-6:
        pivot = np.float32(CONTRAST_PIVOT)
        x = pivot * np.power(x / pivot, np.float32(params.contrast))
    if abs(params.gamma - 1.0) > 1e-6:
        x = np.power(x, np.float32(1.0 / params.gamma))
    x = apply_display_transform(x, params.display_transform)

    rgb8 = np.clip(np.nan_to_num(x, nan=0.0) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    errstate.__exit__(None, None, None)
    rgb8 = apply_saturation(rgb8, params.saturation, bgr)
    rgb8 = apply_channel_view(rgb8, params.channel, alpha, bgr)
    return np.ascontiguousarray(rgb8)


def grade_linear(frame: np.ndarray, params: GradeParams) -> np.ndarray:
    """
    Apply exposure, gain, lift, contrast and gamma, stopping before display.

    Used when OpenColorIO owns the display transform: the grade still happens
    in scene linear, and OCIO takes it from there.
    """
    x = np.ascontiguousarray(frame, dtype=np.float32)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        x = x * np.float32(2.0**params.exposure)
        x = x * np.float32(params.gain) + np.float32(params.lift)
        x = np.maximum(x, 0.0)
        if abs(params.contrast - 1.0) > 1e-6:
            pivot = np.float32(CONTRAST_PIVOT)
            x = pivot * np.power(x / pivot, np.float32(params.contrast))
        if abs(params.gamma - 1.0) > 1e-6:
            x = np.power(x, np.float32(1.0 / params.gamma))
        x = np.nan_to_num(x, nan=0.0, posinf=65504.0, neginf=0.0)
    return x


def float_to_display(x: np.ndarray, params: "GradeParams", bgr: bool = False) -> np.ndarray:
    """Clip a display-referred float image to 8 bits, with saturation."""
    rgb8 = np.clip(np.nan_to_num(x, nan=0.0) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    rgb8 = apply_saturation(rgb8, params.saturation, bgr)
    rgb8 = apply_channel_view(rgb8, params.channel, None, bgr)
    return np.ascontiguousarray(rgb8)


os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")

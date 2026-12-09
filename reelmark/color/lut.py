"""1D/3D LUT compilation and frame indexing helpers."""

import numpy as np

from reelmark.color.transfer import (
    _TRANSFER_ERRSTATE,
    GradeParams,
    apply_display_transform,
    apply_input_transform,
)
from reelmark.constants import CONTRAST_PIVOT, LUMA_COEFFICIENTS, LUT_SIZE_HIGH
from reelmark.theme import FLOAT_INDEX_SHIFT, FLOAT_LUT_SIZE


def lut_domain(source_is_float: bool, lut_size: int) -> np.ndarray:
    """
    Scene values that each table entry stands for.

    Integer sources cover 0..1 linearly. Float sources use the exact inverse of
    the bit pattern index, so entry i stands for the float whose top 16 bits
    are i. Infinities and NaNs are pinned to a large finite value.
    """
    if source_is_float:
        codes = (np.arange(lut_size, dtype=np.uint32) << FLOAT_INDEX_SHIFT).view(np.float32)
        # Entries whose sign bit is set stand for genuinely negative scene
        # values; they are kept, so lift and gain treat them exactly as the
        # full precision path does.
        return np.nan_to_num(codes, nan=0.0, posinf=65504.0, neginf=-65504.0).astype(np.float32)
    return np.linspace(0.0, 1.0, lut_size, dtype=np.float32)


def build_lut(params: GradeParams, source_is_float: bool, lut_size: int) -> np.ndarray:
    """
    Compile the per-channel part of the grade into a uint8 table.

    Returns an array of shape (lut_size,) mapping a quantized source value to
    the display-encoded 8-bit result.
    """
    # The domain is every representable float, including values no picture
    # holds. Those overflow to infinity on the way through and clip correctly
    # at the end, so the arithmetic warnings are noise and are silenced rather
    # than printed once per table rebuild.
    with np.errstate(**_TRANSFER_ERRSTATE):
        x = lut_domain(source_is_float, lut_size)

        # File values to scene linear.
        x = apply_input_transform(x, params.input_transform, source_is_float)

        # Exposure, then gain and lift.
        x = x * np.float32(2.0**params.exposure)
        x = x * np.float32(params.gain) + np.float32(params.lift)
        x = np.maximum(x, 0.0)

        # Contrast around the standard 18% pivot.
        if abs(params.contrast - 1.0) > 1e-6:
            pivot = np.float32(CONTRAST_PIVOT)
            x = pivot * np.power(np.maximum(x, 0.0) / pivot, np.float32(params.contrast))

        # Viewer gamma.
        if abs(params.gamma - 1.0) > 1e-6:
            x = np.power(np.maximum(x, 0.0), np.float32(1.0 / params.gamma))

        # Display encoding.
        x = apply_display_transform(x, params.display_transform)

        return np.clip(np.nan_to_num(x, nan=0.0) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)


def saturation_matrix(saturation: float, bgr: bool = False) -> np.ndarray:
    """
    3x3 matrix that scales chroma around Rec.709 luma.

    Movie frames stay in the BGR order OpenCV produces, so the luma weights are
    reversed to match rather than paying for a colour conversion per frame.
    """
    red, green, blue = LUMA_COEFFICIENTS[::-1] if bgr else LUMA_COEFFICIENTS
    inverse = 1.0 - saturation
    return np.array(
        [
            [inverse * red + saturation, inverse * green, inverse * blue],
            [inverse * red, inverse * green + saturation, inverse * blue],
            [inverse * red, inverse * green, inverse * blue + saturation],
        ],
        dtype=np.float32,
    )


class FrameIndex:
    """
    A frame quantized to table indices.

    Building this is the expensive step for float sources, so it is cached and
    reused while the user drags grade sliders.
    """

    __slots__ = ("data", "mode", "lut_size", "has_alpha", "alpha")

    def __init__(self, data: np.ndarray, mode: str, lut_size: int, alpha=None):
        self.data = data
        self.mode = mode
        self.lut_size = lut_size
        self.alpha = alpha
        self.has_alpha = alpha is not None

    @property
    def nbytes(self) -> int:
        """Memory footprint, so the playback cache can budget itself."""
        total = self.data.nbytes
        if self.alpha is not None:
            total += self.alpha.nbytes
        return total

    @property
    def shape(self):
        return self.data.shape

    def crop(self, y0: int, y1: int, x0: int, x1: int) -> "FrameIndex":
        """
        A sub rectangle, still an index.

        A FrameIndex is not an array and cannot be sliced directly: the data
        and the alpha have to travel together and the mode and table size have
        to come with them.
        """
        return FrameIndex(
            self.data[y0:y1, x0:x1],
            self.mode,
            self.lut_size,
            None if self.alpha is None else self.alpha[y0:y1, x0:x1],
        )


def quantize(frame: np.ndarray) -> FrameIndex:
    """
    Convert a decoded frame into table indices.

    uint8 frames index a 256 entry table directly, 16-bit frames are shifted
    down to 12 bits, and float frames are indexed in log2 space.
    """
    alpha = None
    if frame.ndim == 3 and frame.shape[2] == 4:
        alpha = frame[:, :, 3]
        frame = frame[:, :, :3]
    if frame.ndim == 2:
        frame = np.repeat(frame[:, :, None], 3, axis=2)

    if frame.dtype == np.uint8:
        return FrameIndex(np.ascontiguousarray(frame), "uint8", 256, alpha)

    if frame.dtype == np.uint16:
        return FrameIndex(np.ascontiguousarray(frame >> 4), "uint16", LUT_SIZE_HIGH, alpha)

    values = np.ascontiguousarray(frame, dtype=np.float32)
    # One shift of the bit pattern is the whole quantization step. Sign, both
    # exponent bytes and seven mantissa bits land in a 16 bit index, which is
    # 128 steps per stop across the entire float range.
    index = (values.view(np.uint32) >> FLOAT_INDEX_SHIFT).astype(np.uint16)
    return FrameIndex(index, "float", FLOAT_LUT_SIZE, alpha)

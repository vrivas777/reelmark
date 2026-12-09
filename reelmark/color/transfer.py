"""Transfer functions (linear, sRGB, Rec.709, log) and grade parameters."""

from dataclasses import asdict, dataclass

import numpy as np

from reelmark.constants import GRADE_RANGES

# The grade table is built across the whole float range, which includes values
# no picture ever holds. np.where evaluates both branches everywhere, so those
# extremes overflow to infinity, clamp correctly a step later, and print a
# warning for every table rebuild. The result is right; the noise is not.
_TRANSFER_ERRSTATE = dict(over="ignore", under="ignore", invalid="ignore")


def srgb_to_linear(x: np.ndarray) -> np.ndarray:
    """sRGB EOTF: encoded values to linear."""
    x = np.asarray(x, dtype=np.float32)
    with np.errstate(**_TRANSFER_ERRSTATE):
        return np.where(x <= 0.04045, x / 12.92, ((np.maximum(x, 0.0) + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(x: np.ndarray) -> np.ndarray:
    """sRGB OETF: linear values to encoded."""
    x = np.maximum(np.asarray(x, dtype=np.float32), 0.0)
    with np.errstate(**_TRANSFER_ERRSTATE):
        return np.where(x <= 0.0031308, x * 12.92, 1.055 * (x ** (1.0 / 2.4)) - 0.055)


def rec709_to_linear(x: np.ndarray) -> np.ndarray:
    """Rec.709 OETF inverse."""
    x = np.asarray(x, dtype=np.float32)
    with np.errstate(**_TRANSFER_ERRSTATE):
        return np.where(x < 0.081, x / 4.5, ((np.maximum(x, 0.0) + 0.099) / 1.099) ** (1.0 / 0.45))


def linear_to_rec709(x: np.ndarray) -> np.ndarray:
    """Rec.709 OETF."""
    x = np.maximum(np.asarray(x, dtype=np.float32), 0.0)
    with np.errstate(**_TRANSFER_ERRSTATE):
        return np.where(x < 0.018, x * 4.5, 1.099 * (x**0.45) - 0.099)


def cineon_to_linear(
    x: np.ndarray, black: float = 95.0, white: float = 685.0, gamma: float = 0.6
) -> np.ndarray:
    """Kodak Cineon log to linear, for 10-bit log DPX plates."""
    x = np.asarray(x, dtype=np.float32) * 1023.0
    gain = 1.0 / (1.0 - 10.0 ** ((black - white) * 0.002 / gamma))
    offset = gain - 1.0
    linear = (10.0 ** ((x - white) * 0.002 / gamma)) * gain - offset
    return np.maximum(linear, 0.0).astype(np.float32)


def apply_input_transform(x: np.ndarray, transform: str, source_is_float: bool) -> np.ndarray:
    """Take file values into scene linear."""
    if transform == "Auto":
        transform = "Linear" if source_is_float else "sRGB"
    if transform == "sRGB":
        return srgb_to_linear(x)
    if transform == "Rec.709":
        return rec709_to_linear(x)
    if transform == "Cineon Log":
        return cineon_to_linear(x)
    return np.asarray(x, dtype=np.float32)


def apply_display_transform(x: np.ndarray, transform: str) -> np.ndarray:
    """Encode linear values for the monitor."""
    x = np.maximum(np.asarray(x, dtype=np.float32), 0.0)
    if transform == "sRGB":
        return linear_to_srgb(x)
    if transform == "Rec.709":
        return linear_to_rec709(x)
    if transform == "Gamma 2.2":
        return x ** (1.0 / 2.2)
    if transform == "Gamma 2.4":
        return x ** (1.0 / 2.4)
    return x


@dataclass
class GradeParams:
    """Every control that affects how a frame is displayed."""

    exposure: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    gamma: float = 1.0
    lift: float = 0.0
    gain: float = 1.0
    input_transform: str = "Auto"
    display_transform: str = "sRGB"
    channel: str = "RGB"
    # OpenColorIO viewing, used instead of `display_transform` when active.
    ocio_input: str = ""
    ocio_display: str = ""
    ocio_view: str = ""
    ocio_quality: str = "Off"
    lut_path: str = ""
    lut_inverse: bool = False

    def clamped(self) -> "GradeParams":
        """Return a copy with every value inside its allowed range."""
        values = asdict(self)
        for name, (low, high, _default) in GRADE_RANGES.items():
            values[name] = float(min(max(values[name], low), high))
        return GradeParams(**values)

    def reset_grade(self) -> None:
        """Restore the grade sliders, leaving the colour transforms alone."""
        for name, (_low, _high, default) in GRADE_RANGES.items():
            setattr(self, name, default)

    @property
    def is_neutral(self) -> bool:
        return all(
            abs(getattr(self, name) - default) < 1e-6 for name, (_low, _high, default) in GRADE_RANGES.items()
        )

    def lut_key(self, source_is_float: bool, lut_size: int) -> tuple:
        """Cache key for the compiled table (saturation is applied separately)."""
        return (
            round(self.exposure, 6),
            round(self.contrast, 6),
            round(self.gamma, 6),
            round(self.lift, 6),
            round(self.gain, 6),
            self.input_transform,
            self.display_transform,
            source_is_float,
            lut_size,
        )

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "GradeParams":
        params = GradeParams()
        for key, value in (data or {}).items():
            if hasattr(params, key):
                setattr(params, key, value)
        return params.clamped()

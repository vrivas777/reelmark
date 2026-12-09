"""Colour pipeline: transfer functions, grade parameters and CPU rendering."""

import numpy as np
import pytest

from reelmark.color.grade import render_exact
from reelmark.color.transfer import (
    GradeParams,
    linear_to_rec709,
    linear_to_srgb,
    rec709_to_linear,
    srgb_to_linear,
)


@pytest.mark.parametrize(
    ("to_linear", "from_linear"),
    [(srgb_to_linear, linear_to_srgb), (rec709_to_linear, linear_to_rec709)],
)
def test_transfer_functions_round_trip(to_linear, from_linear):
    values = np.linspace(0.0, 1.0, 257, dtype=np.float32)
    assert np.allclose(from_linear(to_linear(values)), values, atol=1e-4)


def test_srgb_reference_points():
    assert srgb_to_linear(np.array([0.0]))[0] == pytest.approx(0.0)
    assert srgb_to_linear(np.array([1.0]))[0] == pytest.approx(1.0, abs=1e-6)
    # Mid grey: sRGB 0.5 is about 21.4% linear.
    assert srgb_to_linear(np.array([0.5]))[0] == pytest.approx(0.214, abs=1e-3)


def test_grade_params_serialise_round_trip():
    params = GradeParams()
    params.exposure = 1.5
    params.saturation = 0.25
    restored = GradeParams.from_dict(params.to_dict())
    assert restored.to_dict() == params.to_dict()
    assert not restored.is_neutral


def test_default_grade_is_neutral():
    assert GradeParams().is_neutral


def test_neutral_grade_leaves_8bit_frame_untouched():
    frame = (np.arange(48 * 3, dtype=np.uint16) % 256).astype(np.uint8).reshape(4, 12, 3)
    out = render_exact(frame, GradeParams(), bgr=True)
    assert out.shape[:2] == frame.shape[:2]
    assert np.abs(out[..., :3].astype(int) - frame.astype(int)).max() <= 1


def test_exposure_brightens():
    frame = np.full((4, 4, 3), 64, dtype=np.uint8)
    params = GradeParams()
    params.exposure = 1.0
    brighter = render_exact(frame, params, bgr=True)
    assert brighter[..., :3].mean() > frame.mean()

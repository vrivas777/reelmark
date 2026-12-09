"""Shared fixtures: a headless Qt application and small generated media."""

import os
import sys
import tempfile

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Keep reviewer settings out of the real user profile.
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="reelmark-settings-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtWidgets  # noqa: E402

from reelmark._optional import cv2  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["reelmark-tests"])
    app.setOrganizationName("ReelmarkTests")
    app.setApplicationName("ReelmarkTests")
    yield app


def gradient_frame(index: int, width: int = 64, height: int = 36) -> np.ndarray:
    """An 8-bit BGR frame whose pixels encode the frame index, so frames are distinguishable."""
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[..., 0] = np.linspace(0, 255, width, dtype=np.uint8)[None, :]
    frame[..., 1] = np.linspace(0, 255, height, dtype=np.uint8)[:, None]
    frame[..., 2] = (index * 20) % 256
    return frame


@pytest.fixture()
def png_sequence(tmp_path):
    """Ten PNG frames numbered 1001-1010."""
    folder = tmp_path / "plate"
    folder.mkdir()
    for frame in range(1001, 1011):
        cv2.imwrite(str(folder / f"shot010_plate_v001.{frame}.png"), gradient_frame(frame))
    return folder


@pytest.fixture()
def movie_file(tmp_path):
    """A 12-frame MP4 movie."""
    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24.0, (64, 36))
    for index in range(12):
        writer.write(gradient_frame(index))
    writer.release()
    return path

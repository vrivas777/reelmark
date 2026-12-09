"""Sequence detection and media sources."""

import numpy as np

from reelmark._optional import cv2
from reelmark.media.factory import load_media
from reelmark.media.sequences import sequence_members

from .conftest import gradient_frame


def test_sequence_members_finds_all_frames(png_sequence):
    first = png_sequence / "shot010_plate_v001.1001.png"
    files, frames = sequence_members(str(first))
    assert frames == list(range(1001, 1011))
    assert len(files) == 10


def test_sequence_source_reads_the_right_frame(png_sequence):
    source = load_media(str(png_sequence / "shot010_plate_v001.1005.png"))
    assert source.kind == "sequence"
    assert source.frame_count == 10
    assert (source.first_frame, source.last_frame) == (1001, 1010)
    image = source.frame(1007)
    assert image is not None
    # Frames encode their index in one channel; whatever the channel order,
    # the decoded frame must match frame 1007 and not a neighbour.
    expected = gradient_frame(1007)
    assert np.array_equal(image[..., :3], expected) or np.array_equal(image[..., :3], expected[..., ::-1])
    source.close()


def test_still_source(tmp_path):
    path = tmp_path / "still.png"
    cv2.imwrite(str(path), gradient_frame(3))
    source = load_media(str(path), as_sequence=False)
    assert source.frame_count == 1
    assert source.frame(source.first_frame) is not None


def test_movie_source(movie_file):
    source = load_media(str(movie_file))
    assert source.kind == "movie"
    assert source.frame_count == 12
    image = source.frame(source.first_frame + 5)
    assert image is not None and image.shape[:2] == (36, 64)
    source.close()

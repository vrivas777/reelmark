"""Detects numbered image sequences on disk."""

import os
import re
from typing import List, Tuple

import numpy as np

SEQUENCE_PATTERN = re.compile(r"^(?P<prefix>.*?)(?P<frame>\d+)(?P<suffix>\.[^.]+)$")


def sequence_members(path: str) -> Tuple[List[str], List[int]]:
    """
    Find every file belonging to the same numbered sequence as `path`.

    Returns (files, frame_numbers) sorted by frame number. A file that is not
    part of a sequence comes back as a single entry.
    """
    directory, filename = os.path.split(os.path.abspath(path))
    match = SEQUENCE_PATTERN.match(filename)
    if not match:
        return [os.path.abspath(path)], [0]

    prefix = match.group("prefix")
    suffix = match.group("suffix")
    padding = len(match.group("frame"))
    candidate = re.compile(
        r"^" + re.escape(prefix) + r"(\d{" + str(padding) + r"})" + re.escape(suffix) + r"$"
    )

    files, frames = [], []
    try:
        entries = os.listdir(directory)
    except OSError:
        entries = [filename]
    for entry in sorted(entries):
        found = candidate.match(entry)
        if found:
            files.append(os.path.join(directory, entry))
            frames.append(int(found.group(1)))

    if not files:
        return [os.path.abspath(path)], [int(match.group("frame"))]

    order = np.argsort(frames)
    return [files[i] for i in order], [frames[i] for i in order]


def sequence_label(path: str, frames: List[int]) -> str:
    """Display name such as shot_010_comp.####.exr [1001-1096]."""
    filename = os.path.basename(path)
    match = SEQUENCE_PATTERN.match(filename)
    if not match or len(frames) < 2:
        return filename
    padding = "#" * len(match.group("frame"))
    name = f"{match.group('prefix')}{padding}{match.group('suffix')}"
    return f"{name} [{frames[0]}-{frames[-1]}]"

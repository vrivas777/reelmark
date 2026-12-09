"""Builds the right media source for a path."""

import os
from typing import List

from reelmark.constants import IMAGE_EXTENSIONS, MOVIE_EXTENSIONS
from reelmark.media.sequences import sequence_members
from reelmark.media.sources import MediaSource, MovieSource, SequenceSource, StillSource


def load_media(path: str, as_sequence: bool = True) -> MediaSource:
    """
    Build the right source for a path.

    Numbered stills are gathered into a sequence unless `as_sequence` is off.
    """
    path = os.path.abspath(path)
    if not os.path.exists(path):
        raise IOError(f"File not found: {path}")

    extension = os.path.splitext(path)[1].lower()
    if extension in MOVIE_EXTENSIONS:
        return MovieSource(path)

    if extension in IMAGE_EXTENSIONS or True:
        if as_sequence:
            files, frames = sequence_members(path)
            if len(files) > 1:
                return SequenceSource(path, files, frames)
        return StillSource(path)

    raise IOError(f"Unsupported file type: {extension}")


def load_many(paths: List[str]) -> List[MediaSource]:
    """
    Load several paths, collapsing files that belong to the same sequence.
    """
    sources: List[MediaSource] = []
    consumed = set()
    for path in paths:
        absolute = os.path.abspath(path)
        if absolute in consumed:
            continue
        try:
            source = load_media(absolute)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(source, SequenceSource):
            consumed.update(source.files)
        else:
            consumed.add(absolute)
        sources.append(source)
    return sources


try:
    import PyOpenColorIO as ocio
except ImportError:  # pragma: no cover
    ocio = None

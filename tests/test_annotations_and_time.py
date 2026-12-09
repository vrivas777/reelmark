"""Annotation store (undo/redo, notes, serialisation) and timecode helpers."""

import pytest

from reelmark.annotations.store import AnnotationStore
from reelmark.annotations.stroke import Stroke
from reelmark.widgets.timeline import format_timecode, parse_time_input


def stroke(x=0.5):
    return Stroke(tool="Brush", color="#ff3b30", width=0.004, points=[(x, 0.5), (x + 0.1, 0.6)])


def test_add_undo_redo(qapp):
    store = AnnotationStore()
    store.add("plate", 1001, stroke())
    store.add("plate", 1001, stroke(0.2))
    assert len(store.strokes("plate", 1001)) == 2
    store.undo()
    assert len(store.strokes("plate", 1001)) == 1
    store.redo()
    assert len(store.strokes("plate", 1001)) == 2
    assert store.annotated_frames("plate") == [1001]


def test_notes_and_round_trip(qapp):
    store = AnnotationStore()
    store.set_author("Ana", "Comp lead")
    store.add("plate", 1004, stroke())
    store.set_note("plate", 1004, "Edge is too hard on the left")
    data = store.to_dict()

    restored = AnnotationStore()
    restored.load_dict(data)
    assert restored.note("plate", 1004) == "Edge is too hard on the left"
    assert [s.to_dict() for s in restored.strokes("plate", 1004)] == [
        s.to_dict() for s in store.strokes("plate", 1004)
    ]
    assert "Ana" in restored.note_author_label("plate", 1004)


def test_erase_hits_stroke(qapp):
    store = AnnotationStore()
    store.add("plate", 1, stroke(0.5))
    assert store.erase_at("plate", 1, 0.5, 0.5, 0.01)
    assert store.strokes("plate", 1) == []


@pytest.mark.parametrize("frame", [0, 1, 23, 24, 86399, 1234567])
def test_timecode_round_trip(frame):
    assert parse_time_input(format_timecode(frame, 24.0), 24.0) == frame


def test_timecode_format():
    assert format_timecode(24 * 3600 + 24 * 61 + 5, 24.0) == "01:01:01:05"
    assert parse_time_input("1050", 24.0) == 1050
    assert parse_time_input("", 24.0) is None

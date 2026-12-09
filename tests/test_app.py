"""End-to-end, headless: open media, annotate, save and reload a session, export."""

import json

import pytest
from PySide6 import QtGui, QtWidgets

from reelmark.annotations.stroke import Stroke
from reelmark.constants import SESSION_EXTENSION
from reelmark.window.main_window import MainWindow


@pytest.fixture()
def window(qapp, monkeypatch):
    # Never block on a dialog during tests.
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", lambda *a, **k: None)
    win = MainWindow([])
    win.show()
    qapp.processEvents()
    yield win
    win.set_playing(False)
    win.close()


def annotate(win, frame, note):
    win.go_to_frame(frame)
    key, current = win.canvas.annotation_key()
    win.store.add(key, current, Stroke(points=[(0.2, 0.2), (0.8, 0.8)]))
    win.store.set_note(key, current, note)


def test_open_step_and_annotate(window, png_sequence, qapp):
    window.open_paths([str(png_sequence / "shot010_plate_v001.1001.png")])
    qapp.processEvents()
    assert window.current_source is not None
    assert window.current_source.frame_count == 10

    window.go_to_frame(1004)
    assert window.canvas.frame_number == 1004
    window.step(1)
    assert window.canvas.frame_number == 1005

    annotate(window, 1006, "Roto chatter on the hair")
    assert window.marked_frames(window.current_source) == [1006]


def test_session_round_trip(window, png_sequence, tmp_path, qapp):
    window.open_paths([str(png_sequence / "shot010_plate_v001.1001.png")])
    annotate(window, 1003, "Grain does not match the plate")
    window.go_to_frame(1008)

    session = tmp_path / f"review{SESSION_EXTENSION}"
    window.session_path = str(session)
    assert window.save_session()
    data = json.loads(session.read_text())
    assert data["current_frame"] == 1008

    fresh = MainWindow([])
    fresh.load_session(str(session))
    qapp.processEvents()
    assert fresh.canvas.frame_number == 1008
    source_path = fresh.current_source.path
    assert fresh.store.note(source_path, 1003) == "Grain does not match the plate"
    fresh.close()


def test_exports(window, png_sequence, tmp_path, monkeypatch, qapp):
    window.open_paths([str(png_sequence / "shot010_plate_v001.1001.png")])
    annotate(window, 1002, "Lift the blacks")
    annotate(window, 1009, "Hold-out missing")

    targets = iter([str(tmp_path / "frame.png"), str(tmp_path / "review.pdf"), str(tmp_path / "notes.txt")])
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (next(targets), ""))

    window.go_to_frame(1002)
    window.export_current_frame()
    image = QtGui.QImage(str(tmp_path / "frame.png"))
    assert not image.isNull() and image.width() == 64

    window.export_annotated_pdf()
    assert (tmp_path / "review.pdf").read_bytes()[:5] == b"%PDF-"

    window.export_notes()
    notes = (tmp_path / "notes.txt").read_text(encoding="utf-8")
    assert "Lift the blacks" in notes and "Hold-out missing" in notes

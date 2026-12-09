"""Per-frame annotation store with undo/redo and serialisation."""

from typing import Dict, List, Optional, Tuple

from PySide6 import QtCore

from reelmark.annotations.stroke import Stroke


class AnnotationStore(QtCore.QObject):
    """
    All annotations for one review session, keyed by source and frame.

    Undo and redo are global and remember which key each operation touched, so
    undoing jumps back to the frame that changed.
    """

    changed = QtCore.Signal(str, int)  # source key, frame

    UNDO_DEPTH = 200

    def __init__(self, parent=None):
        super().__init__(parent)
        self._strokes: Dict[Tuple[str, int], List[Stroke]] = {}
        self._notes: Dict[Tuple[str, int], str] = {}
        # Who wrote each note and when. Held beside the text rather than in
        # it, so old sessions still load and the note stays plain text.
        self._note_meta: Dict[Tuple[str, int], dict] = {}
        self._author = {"name": "", "role": ""}
        self._undo: List[Tuple[str, int, List[Stroke]]] = []
        self._redo: List[Tuple[str, int, List[Stroke]]] = []

    # -- access -----------------------------------------------------------
    def strokes(self, source_key: str, frame: int) -> List[Stroke]:
        return self._strokes.get((source_key, frame), [])

    def has_annotations(self, source_key: str, frame: int) -> bool:
        return bool(self._strokes.get((source_key, frame)))

    def annotated_frames(self, source_key: str) -> List[int]:
        return sorted(
            frame for (key, frame), strokes in self._strokes.items() if key == source_key and strokes
        )

    def all_annotated(self) -> List[Tuple[str, int]]:
        return sorted(key for key, strokes in self._strokes.items() if strokes)

    def note(self, source_key: str, frame: int) -> str:
        return self._notes.get((source_key, frame), "")

    def set_author(self, name: str, role: str) -> None:
        """Whoever is signed in now. Stamped onto notes as they are written."""
        self._author = {"name": name or "", "role": role or ""}

    def note_meta(self, source_key: str, frame: int) -> dict:
        """Author, role and time for one note, empty when it was never set."""
        return self._note_meta.get((source_key, frame), {})

    def note_author_label(self, source_key: str, frame: int) -> str:
        meta = self.note_meta(source_key, frame)
        name = (meta.get("name") or "").strip()
        if not name:
            return ""
        role = (meta.get("role") or "").strip()
        return f"{name}  ·  {role}" if role else name

    def set_note(self, source_key: str, frame: int, text: str) -> None:
        key = (source_key, frame)
        if text.strip():
            changed = self._notes.get(key) != text
            self._notes[key] = text
            if changed or key not in self._note_meta:
                self._note_meta[key] = {
                    "name": self._author.get("name", ""),
                    "role": self._author.get("role", ""),
                    "written": QtCore.QDateTime.currentDateTime().toString(QtCore.Qt.DateFormat.ISODate),
                }
        else:
            self._notes.pop(key, None)
            self._note_meta.pop(key, None)
        self.changed.emit(source_key, frame)

    def total_count(self) -> int:
        return sum(len(strokes) for strokes in self._strokes.values())

    # -- editing ----------------------------------------------------------
    def _snapshot(self, source_key: str, frame: int) -> None:
        current = [Stroke.from_dict(s.to_dict()) for s in self.strokes(source_key, frame)]
        self._undo.append((source_key, frame, current))
        if len(self._undo) > self.UNDO_DEPTH:
            self._undo.pop(0)
        self._redo.clear()

    def add(self, source_key: str, frame: int, stroke: Stroke) -> None:
        self._snapshot(source_key, frame)
        self._strokes.setdefault((source_key, frame), []).append(stroke)
        self.changed.emit(source_key, frame)

    def erase_at(self, source_key: str, frame: int, x: float, y: float, radius: float) -> bool:
        """Remove strokes touched by the eraser. Returns True if anything went."""
        strokes = self._strokes.get((source_key, frame))
        if not strokes:
            return False
        keep = [stroke for stroke in strokes if not stroke.hits(x, y, radius)]
        if len(keep) == len(strokes):
            return False
        self._snapshot(source_key, frame)
        self._strokes[(source_key, frame)] = keep
        self.changed.emit(source_key, frame)
        return True

    def clear_frame(self, source_key: str, frame: int) -> None:
        if not self.strokes(source_key, frame):
            return
        self._snapshot(source_key, frame)
        self._strokes[(source_key, frame)] = []
        self.changed.emit(source_key, frame)

    def clear_source(self, source_key: str) -> None:
        for key in [k for k in self._strokes if k[0] == source_key]:
            self._strokes[key] = []
        self.changed.emit(source_key, -1)

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> Optional[Tuple[str, int]]:
        if not self._undo:
            return None
        source_key, frame, strokes = self._undo.pop()
        current = [Stroke.from_dict(s.to_dict()) for s in self.strokes(source_key, frame)]
        self._redo.append((source_key, frame, current))
        self._strokes[(source_key, frame)] = strokes
        self.changed.emit(source_key, frame)
        return source_key, frame

    def redo(self) -> Optional[Tuple[str, int]]:
        if not self._redo:
            return None
        source_key, frame, strokes = self._redo.pop()
        current = [Stroke.from_dict(s.to_dict()) for s in self.strokes(source_key, frame)]
        self._undo.append((source_key, frame, current))
        self._strokes[(source_key, frame)] = strokes
        self.changed.emit(source_key, frame)
        return source_key, frame

    # -- persistence ------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "strokes": [
                {
                    "source": key[0],
                    "frame": key[1],
                    "strokes": [stroke.to_dict() for stroke in strokes],
                }
                for key, strokes in self._strokes.items()
                if strokes
            ],
            "notes": [
                dict(
                    {"source": key[0], "frame": key[1], "text": text},
                    **self._note_meta.get(key, {}),
                )
                for key, text in self._notes.items()
            ],
        }

    def load_dict(self, data: dict) -> None:
        self._strokes.clear()
        self._notes.clear()
        self._undo.clear()
        self._redo.clear()
        for entry in (data or {}).get("strokes", []):
            key = (entry.get("source", ""), int(entry.get("frame", 0)))
            self._strokes[key] = [Stroke.from_dict(s) for s in entry.get("strokes", [])]
        self._note_meta.clear()
        for entry in (data or {}).get("notes", []):
            key = (entry.get("source", ""), int(entry.get("frame", 0)))
            self._notes[key] = entry.get("text", "")
            if entry.get("name"):
                self._note_meta[key] = {
                    "name": entry.get("name", ""),
                    "role": entry.get("role", ""),
                    "written": entry.get("written", ""),
                }
        self.changed.emit("", -1)

"""Main window: session persistence and every export path."""

import json
import os
from typing import List

from PySide6 import QtCore, QtWidgets

from reelmark.color.transfer import GradeParams
from reelmark.constants import APP_NAME, APP_VERSION, SESSION_EXTENSION
from reelmark.review.identity import ReviewUser, ReviewUserDialog
from reelmark.review.pdf import write_review_pdf
from reelmark.widgets.timeline import format_timecode
from reelmark.window.playback import PlaybackMixin


class MainWindow(PlaybackMixin):
    """Session persistence and every export path."""

    def session_dict(self) -> dict:
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "sources": [source.path for source in self.sources],
            "source_layout": self.source_list.structure(),
            "loop_mode": self._loop_mode,
            "grades": {path: params.to_dict() for path, params in self.grades.items()},
            "annotations": self.store.to_dict(),
            "reviewer": self.user.to_dict(),
            "current_source": self.source_list.currentRow(),
            "current_frame": self.canvas.frame_number,
            "display_mode": self.timeline.display_mode(),
            "compare": {
                "mode": self.compare_panel.mode,
                "source": self.compare_panel.source_combo.currentText(),
                "offset": self.compare_panel.offset_spin.value(),
                "wipe": self.compare_panel.wipe,
                "vertical": self.compare_panel.orientation_combo.currentText() == "Vertical",
            },
        }

    def save_session(self) -> bool:
        path = self.session_path
        if not path:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self,
                "Save review session",
                f"review_session{SESSION_EXTENSION}",
                f"Review sessions (*{SESSION_EXTENSION})",
            )
            if not path:
                return False
            if not path.lower().endswith(SESSION_EXTENSION):
                path += SESSION_EXTENSION
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(self.session_dict(), handle, indent=2)
        except OSError as error:
            QtWidgets.QMessageBox.critical(self, APP_NAME, f"Could not save:\n{error}")
            return False
        self.session_path = path
        self.status.showMessage(f"Session saved to {path}", 5000)
        return True

    def open_session_dialog(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open review session", "", f"Review sessions (*{SESSION_EXTENSION} *.json)"
        )
        if path:
            self.load_session(path)

    def load_session(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            QtWidgets.QMessageBox.critical(self, APP_NAME, f"Could not open:\n{error}")
            return

        self.source_list.clear()
        for source in self.sources:
            source.close()
        self.sources.clear()

        missing = []
        for source_path in data.get("sources", []):
            if os.path.exists(source_path):
                try:
                    self.open_paths([source_path])
                    continue
                except Exception:  # noqa: BLE001
                    pass
            missing.append(source_path)

        self.grades = {
            path_key: GradeParams.from_dict(values) for path_key, values in (data.get("grades") or {}).items()
        }
        self.store.load_dict(data.get("annotations") or {})
        self.timeline.set_display_mode(data.get("display_mode", "frames"))

        # Folders are restored after every source is loaded, so the leaf rows
        # the layout refers to already exist. Sources missing from the file
        # fall back to the root of the tree.
        layout = data.get("source_layout")
        if layout:
            self.source_list.apply_structure(layout)

        loop_mode = data.get("loop_mode")
        if loop_mode in self.transport.LOOP_MODES:
            self.transport.set_loop_mode(loop_mode)
            self._loop_mode = loop_mode

        row = int(data.get("current_source", 0) or 0)
        if 0 <= row < len(self.sources):
            # Call directly: the row may already be current, in which case the
            # list would not emit and the restored grade would never load.
            self.source_list.setCurrentRow(row)
            self.select_source(row)
            self.go_to_frame(int(data.get("current_frame", 1) or 1))

        self.session_path = path
        self._refresh_annotation_markers()
        if missing:
            QtWidgets.QMessageBox.warning(
                self,
                APP_NAME,
                "These files from the session were not found:\n\n" + "\n".join(missing[:10]),
            )

    # -- exports ----------------------------------------------------------
    def export_current_frame(self) -> None:
        image = self.canvas.export_frame_image(with_annotations=True)
        if image is None:
            QtWidgets.QMessageBox.information(self, APP_NAME, "There is no frame to export.")
            return
        source = self.current_source
        default = f"{os.path.splitext(source.name)[0]}_{self.canvas.frame_number:04d}.png"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export frame", default, "PNG image (*.png);;JPEG image (*.jpg)"
        )
        if not path:
            return
        if image.save(path):
            self.status.showMessage(f"Frame exported to {path}", 5000)
        else:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "The frame could not be saved.")

    def export_annotated_frames(self) -> None:
        source = self.current_source
        if source is None:
            return
        frames = self.store.annotated_frames(source.path)
        if not frames:
            QtWidgets.QMessageBox.information(self, APP_NAME, "This source has no annotated frames yet.")
            return
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Choose a folder for the annotated frames"
        )
        if not directory:
            return

        current = self.canvas.frame_number
        base = os.path.splitext(os.path.basename(source.name))[0]
        written = 0
        progress = QtWidgets.QProgressDialog("Exporting annotated frames...", "Cancel", 0, len(frames), self)
        progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        for index, frame in enumerate(frames):
            progress.setValue(index)
            if progress.wasCanceled():
                break
            self.canvas.set_frame(frame)
            image = self.canvas.export_frame_image(with_annotations=True)
            if image is not None and image.save(os.path.join(directory, f"{base}_note_{frame:04d}.png")):
                written += 1
        progress.setValue(len(frames))
        self.canvas.set_frame(current)
        self._sync_frame_ui()
        QtWidgets.QMessageBox.information(
            self, APP_NAME, f"Exported {written} annotated frames to:\n{directory}"
        )

    def _on_quality_changed(self, _index: int) -> None:
        """Change what the cache holds, and rebuild it at the new size."""
        self._warned_cache_full = False
        choice = self.quality_combo.currentData()
        self.canvas.cache_width_choice = int(choice or 0)
        # The decoded frame was prepared for the old cache size, so drop it too
        # or the zoomed view keeps showing the previous resolution until the
        # playhead moves.
        self.canvas._frame = None
        self.canvas._frame_loaded_for = -1
        self.canvas.cache.invalidate()
        if self.canvas.compare_cache is not None:
            self.canvas.compare_cache.invalidate()
        self.canvas._display_key = None
        self.restart_caching()

        size = self.canvas.cache_size()
        source = self.current_source
        if source is not None and size[0]:
            frames = max(1, source.last_frame - source.first_frame + 1)
            per_frame = size[0] * size[1] * 6 / (1024.0 * 1024.0)
            total = per_frame * frames / 1024.0
            self.status.showMessage(
                f"Cache at {size[0]}x{size[1]}  ·  {per_frame:.1f} MB per frame  ·  "
                f"{total:.1f} GB for {frames} frames",
                8000,
            )
        self.canvas.update()

    def refresh_user_button(self) -> None:
        self.user_button.setText(f"  {self.user.label()}  ")

    def prompt_for_user(self) -> bool:
        """Ask who is reviewing, and remember the answer until they sign out."""
        dialog = ReviewUserDialog(self.user, self)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return False
        self.user = dialog.user()
        self.user.save()
        self.store.set_author(self.user.name, self.user.role)
        self.refresh_user_button()
        self.status.showMessage(f"Signed in as {self.user.full_label()}", 5000)
        return True

    def ensure_user(self) -> None:
        """Asked once, on the first run that has nobody signed in."""
        if self.user.valid:
            self.refresh_user_button()
            return
        self.prompt_for_user()
        self.refresh_user_button()

    def sign_out(self) -> None:
        ReviewUser.clear()
        self.user = ReviewUser()
        self.store.set_author("", "")
        self.refresh_user_button()
        self.status.showMessage("Signed out", 4000)

    def marked_frames(self, source) -> List[int]:
        """
        Every frame worth jumping to: drawn on, written on, or both.

        A note with no strokes still counts. Plenty of review comments are
        just a sentence about a frame nobody needed to draw over.
        """
        if source is None:
            return []
        frames = set(self.store.annotated_frames(source.path))
        frames.update(
            frame
            for (key, frame), text in self.store._notes.items()  # noqa: SLF001
            if key == source.path and text.strip()
        )
        return sorted(frames)

    def jump_to_annotation(self, direction: int) -> None:
        """Move to the next or previous marked frame, wrapping at the ends."""
        source = self.current_source
        frames = self.marked_frames(source)
        if not frames:
            self.status.showMessage("No annotated frames on this source yet", 4000)
            return

        self.set_playing(False)
        current = self.canvas.frame_number
        if direction >= 0:
            later = [frame for frame in frames if frame > current]
            target = later[0] if later else frames[0]
        else:
            earlier = [frame for frame in frames if frame < current]
            target = earlier[-1] if earlier else frames[-1]

        self.canvas.set_frame(target)
        self._sync_frame_ui()
        position = frames.index(target) + 1
        self.status.showMessage(f"Annotated frame {position} of {len(frames)}  ·  frame {target}", 4000)

    def export_annotated_pdf(self) -> None:
        """Write every marked frame and its note out as a review PDF."""
        source = self.current_source
        if source is None:
            return
        frames = self.marked_frames(source)
        if not frames:
            QtWidgets.QMessageBox.information(
                self, APP_NAME, "This source has no annotated frames or notes yet."
            )
            return

        base = os.path.splitext(os.path.basename(source.name))[0]
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export review PDF", f"{base}_review_notes.pdf", "PDF document (*.pdf)"
        )
        if not path:
            return

        current = self.canvas.frame_number
        entries = []
        progress = QtWidgets.QProgressDialog("Rendering annotated frames...", "Cancel", 0, len(frames), self)
        progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        try:
            for index, frame in enumerate(frames):
                progress.setValue(index)
                if progress.wasCanceled():
                    return
                self.canvas.set_frame(frame)
                image = self.canvas.export_frame_image(with_annotations=True)
                if image is None or image.isNull():
                    continue
                meta = self.store.note_meta(source.path, frame)
                written = (meta.get("written") or "")[:16].replace("T", " ")
                entries.append(
                    {
                        "frame": frame,
                        "timecode": format_timecode(frame, source.fps),
                        "note": self.store.note(source.path, frame),
                        "strokes": len(self.store.strokes(source.path, frame)),
                        "author": self.store.note_author_label(source.path, frame),
                        "written": written,
                        "image": image,
                    }
                )
            progress.setValue(len(frames))
        finally:
            self.canvas.set_frame(current)
            self._sync_frame_ui()

        if not entries:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "None of the marked frames could be rendered.")
            return

        meta = {
            "name": source.name,
            "path": source.path,
            "resolution": f"{source.width} x {source.height}",
            "fps": f"{source.fps:g} fps",
            "depth": source.depth,
            "reviewer": self.user.full_label() if self.user.valid else "",
        }
        if write_review_pdf(path, entries, meta):
            self.status.showMessage(f"Review PDF written to {path}", 6000)
            QtWidgets.QMessageBox.information(
                self,
                APP_NAME,
                f"{len(entries)} annotated frames written to:\n{path}",
            )
        else:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "The PDF could not be written.")

    def export_sketch_page(self) -> None:
        image = self.sketch_tab.canvas.export_page_image()
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export sketch page",
            f"sketch_page_{self.sketch_tab.canvas.page + 1:02d}.png",
            "PNG image (*.png)",
        )
        if not path:
            return
        if image.save(path):
            self.status.showMessage(f"Sketch page exported to {path}", 5000)

    def export_notes(self) -> None:
        entries = []
        for source in self.sources:
            for frame in sorted(
                set(self.store.annotated_frames(source.path))
                | {
                    key[1]
                    for key in self.store._notes  # noqa: SLF001 - internal by design
                    if key[0] == source.path
                }
            ):
                meta = self.store.note_meta(source.path, frame)
                entries.append(
                    (
                        source.name,
                        frame,
                        format_timecode(frame, source.fps),
                        len(self.store.strokes(source.path, frame)),
                        meta.get("name", ""),
                        meta.get("role", ""),
                        (meta.get("written", "") or "")[:16].replace("T", " "),
                        self.store.note(source.path, frame).replace("\n", " "),
                    )
                )
        if not entries:
            QtWidgets.QMessageBox.information(self, APP_NAME, "There are no notes to export.")
            return

        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export review notes", "review_notes.csv", "CSV file (*.csv)"
        )
        if not path:
            return
        import csv

        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(
                    [
                        "Source",
                        "Frame",
                        "Timecode",
                        "Marks",
                        "Reviewer",
                        "Role",
                        "Written",
                        "Note",
                    ]
                )
                writer.writerows(entries)
        except OSError as error:
            QtWidgets.QMessageBox.critical(self, APP_NAME, f"Could not save:\n{error}")
            return
        self.status.showMessage(f"Review notes exported to {path}", 6000)

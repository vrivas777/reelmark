"""Opening, dropping and selecting media, and playback-cache control."""

from typing import List, Optional

from PySide6 import QtCore, QtWidgets

from reelmark.color.aces_configs import extract_bundled
from reelmark.color.transfer import GradeParams
from reelmark.constants import APP_NAME, file_filter
from reelmark.media.factory import load_many
from reelmark.media.sources import MediaSource


class ShellMediaMixin:
    """Opening, dropping and selecting media, and playback-cache control."""

    # -- media ------------------------------------------------------------
    def open_media_dialog(self) -> None:
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Open media", "", file_filter())
        if paths:
            self.open_paths(paths)

    def open_paths(self, paths: List[str]) -> None:
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            sources = load_many(paths)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        if not sources:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "None of those files could be opened.")
            return

        for source in sources:
            self.sources.append(source)
            self.grades.setdefault(
                source.path,
                GradeParams(input_transform=source.suggested_input_transform()),
            )
            item = QtWidgets.QListWidgetItem(source.name)
            item.setToolTip(f"{source.path}\n{source.summary()}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, getattr(source, "kind", ""))
            self.source_list.addItem(item)

        self.source_list.setCurrentRow(len(self.sources) - 1)
        self.compare_panel.set_sources([source.name for source in self.sources])

    def select_source(self, row: int) -> None:
        if not (0 <= row < len(self.sources)):
            return
        self.set_playing(False)
        source = self.sources[row]
        self.canvas.set_source(source)
        self.canvas.set_params(self.grades.setdefault(source.path, GradeParams()))
        self.color_panel.set_params(self.grades[source.path])
        self.timeline.set_range(source.first_frame, source.last_frame)
        self.timeline.set_fps(source.fps)
        self.timeline.set_current_frame(source.first_frame)
        self.transport.set_fps_text(source.fps)
        self._load_audio(source)
        self.canvas.fit_to_window()
        self.canvas.cache.invalidate()
        self.restart_caching()
        self._refresh_annotation_markers()
        self._sync_frame_ui()
        self._update_status()

    def remove_current_source(self) -> None:
        row = self.source_list.currentRow()
        if not (0 <= row < len(self.sources)):
            return
        source = self.sources.pop(row)
        source.close()
        self.source_list.takeItem(row)
        if self.sources:
            self.source_list.setCurrentRow(min(row, len(self.sources) - 1))
        else:
            self.audio.close()
            self.audio_label.setText("")
            self.canvas.set_source(None)
            self._update_status()

    @property
    def current_source(self) -> Optional[MediaSource]:
        row = self.source_list.currentRow()
        return self.sources[row] if 0 <= row < len(self.sources) else None

    # -- drag and drop ----------------------------------------------------
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        # Without this the drop is refused on some Windows shells and the
        # cursor never shows the copy hint.
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        """
        Take the paths and get out of the handler.

        While this runs, Explorer is still sitting inside the drag operation
        waiting for it to return. Opening media from here means decoding,
        starting threads and possibly raising a dialog, all inside that
        window, and Windows takes the whole process down for it. The paths
        are stashed and opened from the event loop a moment later instead.
        """
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        event.acceptProposedAction()
        if not paths:
            return
        self._pending_drop = paths
        QtCore.QTimer.singleShot(0, self._open_pending_drop)

    def _open_pending_drop(self) -> None:
        """Open what the last drop handed over, now that the drop has ended."""
        paths = getattr(self, "_pending_drop", None)
        self._pending_drop = None
        if paths:
            self.open_paths(paths)

    # -- panel handlers ---------------------------------------------------
    def _on_params_changed(self) -> None:
        # When Grade B is on, the colour panel is editing the compare clip, so
        # its params go to that clip's grade and into the compare view, and
        # the A grade is left untouched.
        if self.canvas.grading_b and self.canvas.compare_source is not None:
            b_source = self.canvas.compare_source
            self.grades[b_source.path] = self.color_panel.params
            self.canvas.compare_params = self.color_panel.params
            self.canvas._display_key = None
            self.canvas.start_compare_caching()
            self.canvas.update()
            return

        source = self.current_source
        if source is not None:
            self.grades[source.path] = self.color_panel.params
        self.canvas.ocio = self.ocio
        self.canvas.set_params(self.color_panel.params)

    def _on_config_chosen(self, name: str) -> None:
        """Pick one of the bundled configs, or fall through to a file dialog."""
        if name == "Load from disk...":
            self.load_ocio_config()
            return
        if name == "No config":
            return
        path = extract_bundled(name)
        if not path:
            QtWidgets.QMessageBox.warning(
                self, APP_NAME, f"The bundled config '{name}' could not be unpacked."
            )
            return
        ok, message = self.ocio.load_config(path)
        if not ok:
            QtWidgets.QMessageBox.warning(self, APP_NAME, message)
            return
        self.canvas.ocio = self.ocio
        self.color_panel.populate_ocio(self.ocio)
        self.canvas.cache.invalidate()
        self.restart_caching()
        self.status.showMessage(f"{name} loaded", 6000)

    def _on_cache_stale(self) -> None:
        """The viewer geometry moved; refill on a short delay, not on every pixel."""
        if not hasattr(self, "_cache_timer"):
            self._cache_timer = QtCore.QTimer(self)
            self._cache_timer.setSingleShot(True)
            self._cache_timer.timeout.connect(self.restart_caching)
        self._cache_timer.start(400)

    def set_cache_enabled(self, enabled: bool) -> None:
        self.canvas.cache_enabled = enabled
        if not enabled:
            self.canvas.cache.invalidate()
            self.cache_label.setText("")
        else:
            self.restart_caching()

    def restart_caching(self) -> None:
        """(Re)start the look ahead fill from the current position."""
        if not self.cache_check.isChecked():
            return
        source = self.current_source
        if source is None or not getattr(source, "cacheable", False):
            self.cache_label.setText("")
            return
        self.canvas.start_caching(self.canvas.frame_number)
        self.canvas.start_compare_caching()

    def _on_cache_progress(self, cached: int, wanted: int) -> None:
        if not wanted:
            self.cache_label.setText("")
            return
        megabytes = self.canvas.cache.megabytes
        size = self.canvas.cache_size()
        resolution = f" · {size[0]}x{size[1]}" if size[0] else ""

        # "full" here means the memory budget filled, not that the whole clip
        # is cached. When the budget runs out before the last frame, say so
        # plainly and stop pretending: the reviewer needs to know the tail is
        # decoding live, and that a smaller cache resolution would hold it all.
        budget_full = self.canvas.cache.full
        if budget_full and cached < wanted:
            fits = cached
            self.cache_label.setText(
                f"{cached}/{wanted} cached · {megabytes:.0f} MB{resolution} · "
                f"RAM budget full — only {fits} frames fit at this resolution"
            )
            if not getattr(self, "_warned_cache_full", False):
                self._warned_cache_full = True
                self.status.showMessage(
                    f"Cache is full at {size[0]}x{size[1]}: {fits} of {wanted} "
                    f"frames fit in memory. Pick a smaller cache resolution "
                    f"(the box next to Cache) to hold the whole clip.",
                    12000,
                )
        else:
            suffix = " · full" if budget_full else ""
            self.cache_label.setText(f"{cached}/{wanted} cached · {megabytes:.0f} MB{resolution}{suffix}")
        self.timeline.set_cached_runs(self.canvas.cache.cached_runs())

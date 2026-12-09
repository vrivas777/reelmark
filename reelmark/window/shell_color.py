"""OCIO configs, LUTs, A/B grading and GPU switching."""

import os

from PySide6 import QtWidgets

from reelmark.color.ocio import OCIO_QUALITY_ON_PAUSE, ocio_lut_file_filter
from reelmark.color.transfer import GradeParams
from reelmark.constants import APP_NAME
from reelmark.gpu.session import describe_environment


class ShellColorMixin:
    """OCIO configs, LUTs, A/B grading and GPU switching."""

    def load_ocio_config(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Load OCIO config", "", "OCIO config (*.ocio);;All files (*)"
        )
        if not path:
            return
        ok, message = self.ocio.load_config(path)
        if not ok:
            QtWidgets.QMessageBox.warning(self, APP_NAME, message)
            return
        self.canvas.ocio = self.ocio
        self.color_panel.populate_ocio(self.ocio)
        self.status.showMessage(message, 6000)

    def load_lut(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load LUT", "", ocio_lut_file_filter())
        if not path:
            return
        if self.ocio.file_processor(path, True) is None:
            QtWidgets.QMessageBox.warning(
                self, APP_NAME, f"That LUT could not be read:\n{os.path.basename(path)}"
            )
            return
        self.canvas.ocio = self.ocio
        self.color_panel.params.lut_path = path
        # Bake into the cache and play back fast. "Always (slow)" runs the LUT
        # on every paint on the interface thread, which is what froze the
        # timeline; the reviewer can still choose it deliberately afterwards.
        if self.color_panel.params.ocio_quality != OCIO_QUALITY_ON_PAUSE:
            self.color_panel.params.ocio_quality = OCIO_QUALITY_ON_PAUSE
            self.color_panel.ocio_quality_combo.setCurrentText(OCIO_QUALITY_ON_PAUSE)
        self.color_panel.set_lut_label(os.path.basename(path))
        self._on_params_changed()
        self.restart_caching()
        self.status.showMessage(f"LUT loaded: {os.path.basename(path)}  ·  baking into cache", 6000)

    def clear_lut(self) -> None:
        self.color_panel.params.lut_path = ""
        self.color_panel.set_lut_label("No LUT")
        self._on_params_changed()
        self.restart_caching()

    def _on_grade_b_toggled(self, on: bool) -> None:
        """Point the Colour tab at the B clip, or back at A."""
        self.canvas.grading_b = on
        if on and self.canvas.compare_source is not None:
            params = self.grades.get(self.canvas.compare_source.path, GradeParams())
            self.color_panel.set_params(params)
            self.side_tabs.setCurrentWidget(self.color_panel)
            self.status.showMessage(f"Colour tab now grades B: {self.canvas.compare_source.name}", 4000)
        else:
            source = self.current_source
            if source is not None:
                self.color_panel.set_params(self.grades.get(source.path, GradeParams()))
            self.status.showMessage("Colour tab grades A again", 3000)

    def _swap_compare(self) -> None:
        """
        Exchange the A and B sources.

        A is whatever is selected in the sources list, B is the compare
        source. Swapping selects B as the active source and points the compare
        at what used to be A, so the wipe shows the same two clips the other
        way round. Each keeps its own grade, since grades are stored per clip.
        """
        panel = self.compare_panel
        b_index = panel.source_combo.currentIndex()
        a_index = self.source_list.currentRow()
        if b_index < 0 or a_index < 0 or a_index >= len(self.sources):
            return
        if b_index == a_index:
            return
        # Select B as the new A.
        self.source_list.setCurrentRow(b_index)
        # Point compare at the old A.
        panel.source_combo.blockSignals(True)
        panel.source_combo.setCurrentIndex(a_index)
        panel.source_combo.blockSignals(False)
        self._on_compare_changed()
        self.status.showMessage("Swapped A and B", 3000)

    def _on_compare_changed(self) -> None:
        """Push the compare settings into the canvas."""
        panel = self.compare_panel
        index = panel.source_combo.currentIndex()
        source = self.sources[index] if 0 <= index < len(self.sources) else None
        self.canvas.compare_mode = panel.mode
        self.canvas.compare_source = source if panel.mode != "Off" else None
        self.canvas.compare_params = (
            self.grades.get(source.path, GradeParams()) if source is not None else GradeParams()
        )
        self.canvas.compare_offset = panel.offset_spin.value()
        self.canvas.wipe_vertical = panel.orientation_combo.currentText() == "Vertical"
        self.canvas.wipe_position = panel.wipe
        self.canvas._display_key = None
        # B gets its own look ahead fill, so a wipe is two lookups rather than
        # two decodes.
        self.canvas.start_compare_caching()
        self.canvas.update()
        if panel.mode != "Off" and source is not None:
            self.status.showMessage(f"Comparing against {source.name} ({panel.mode})", 4000)

    def set_gpu_enabled(self, enabled: bool) -> None:
        """
        Kept so older saved sessions can still ask for the shader backend.

        The answer is always no. The path is gone: it uploaded each frame to
        the card and read it back over the bus, which cost more than the table
        lookup it replaced, and it took the process down doing it.
        """
        self.canvas.use_gpu = False
        self.canvas._display_key = None
        self.canvas.update()
        return
        # -- unreachable, kept for reference -----------------------------

        if not self.gpu.enabled and not self.gpu.start():
            self.gpu_check.setChecked(False)
            self.gpu_label.setText("")
            QtWidgets.QMessageBox.information(
                self,
                APP_NAME,
                "The GPU path could not start, so the viewer stays on the CPU.\n\n"
                f"{self.gpu.status}\n\n"
                "Everything still works; only the shader is unavailable.",
            )
            return

        if self.ocio.loaded and self.color_panel.params.ocio_display:
            processor = self.ocio.display_processor(
                self.color_panel.params.ocio_input,
                self.color_panel.params.ocio_display,
                self.color_panel.params.ocio_view,
            )
            self.gpu.set_ocio_processor(processor)

        self.canvas.gpu = self.gpu
        self.canvas.use_gpu = True
        self.gpu_label.setText("shader")
        self.canvas._display_key = None
        self.canvas.update()
        self.status.showMessage(f"GPU: {self.gpu.status}", 6000)

    def _on_gpu_failed(self, message: str) -> None:
        """Nothing runs on the GPU any more, but stay safe if something does."""
        self.canvas.use_gpu = False
        self.status.showMessage(f"GPU disabled: {message}", 8000)

    def show_gpu_info(self) -> None:
        lines = [f"<b>GPU status</b><br>{self.gpu.status}<br><br>"]
        for name, value in describe_environment(self.gpu).items():
            lines.append(f"{name}: {value}<br>")
        if self.gpu.processor.renderer:
            lines.append(f"Renderer: {self.gpu.processor.renderer}<br>")
        if self.gpu.processor.shader_log:
            lines.append(f"<br><b>Shader log</b><br><pre>{self.gpu.processor.shader_log[:1200]}</pre>")
        QtWidgets.QMessageBox.information(self, f"{APP_NAME} - GPU", "".join(lines))

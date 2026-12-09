"""Drawing tools, view toggles, undo/redo and status updates."""

from PySide6 import QtWidgets

from reelmark.constants import CHANNEL_VIEWS
from reelmark.widgets.canvas.image_canvas import SKETCH_SOURCE_KEY
from reelmark.widgets.timeline import format_timecode


class ShellToolsMixin:
    """Drawing tools, view toggles, undo/redo and status updates."""

    def _on_tool_changed(self, name: str) -> None:
        self.canvas.tool = name
        self.sketch_tab.canvas.tool = name

    def _on_color_changed(self, color: str) -> None:
        self.canvas.color = color
        self.sketch_tab.canvas.color = color

    def _on_width_changed(self, width: float) -> None:
        self.canvas.brush_width = width
        self.sketch_tab.canvas.brush_width = width

    def _on_text_requested(self, x: float, y: float) -> None:
        text, accepted = QtWidgets.QInputDialog.getText(self, "Annotation text", "Text:")
        if accepted and text.strip():
            self.canvas.add_text(x, y, text)

    def _on_sketch_text_requested(self, x: float, y: float) -> None:
        text, accepted = QtWidgets.QInputDialog.getText(self, "Sketch text", "Text:")
        if accepted and text.strip():
            self.sketch_tab.canvas.add_text(x, y, text)

    def toggle_fullscreen(self) -> None:
        """
        Presentation mode.

        The side panels and the toolbar are hidden so the picture fills the
        display, which is what a review with a client in the room wants. Escape
        or F11 brings the interface back exactly as it was.
        """
        if self.isFullScreen():
            self.exit_fullscreen()
            return
        self._pre_fullscreen = {
            "side": self.side_panel.isVisible() if hasattr(self, "side_panel") else True,
            "toolbar": self.toolbar.isVisible() if hasattr(self, "toolbar") else True,
        }
        if hasattr(self, "side_panel"):
            self.side_panel.hide()
        if hasattr(self, "toolbar"):
            self.toolbar.hide()
        self.showFullScreen()

    def exit_fullscreen(self) -> None:
        if not self.isFullScreen():
            return
        self.showNormal()
        state = getattr(self, "_pre_fullscreen", {})
        if hasattr(self, "side_panel") and state.get("side", True):
            self.side_panel.show()
        if hasattr(self, "toolbar") and state.get("toolbar", True):
            self.toolbar.show()

    def _on_checker_toggled(self, on: bool) -> None:
        """
        Turn the transparency checkerboard on, and say when it will do nothing.

        The checkerboard only shows through transparent pixels. A .mov or a
        flattened plate has no alpha, so it stays hidden behind an opaque
        picture and looks like it is not working; this makes that explicit.
        """
        self.canvas.set_checker(on)
        if on:
            has_alpha = getattr(self.canvas.source, "has_alpha_channel", False)
            if not has_alpha:
                self.status.showMessage(
                    "Checkerboard is on, but this clip has no transparency to "
                    "show it through (no alpha channel)",
                    6000,
                )
            else:
                self.status.showMessage("Checkerboard shows through transparent areas", 4000)

    def _on_invert_alpha(self, on: bool) -> None:
        """
        Invert the alpha view.

        Inverting only means something in the Alpha view, so turning it on
        switches to that channel, and turning it off returns to RGB rather
        than leaving the viewer stuck on a grey alpha nobody asked to keep.
        """
        self.canvas.set_flip_alpha(on)
        if on:
            self.set_channel("Alpha")
            if not getattr(self.canvas.source, "has_alpha_channel", True):
                self.status.showMessage("This source has no alpha; showing inverted luminance", 5000)
        elif self.color_panel.channel_combo.currentText() == "Alpha":
            # Leaving invert while still on the alpha view: go back to colour.
            self.set_channel("RGB")

    def set_channel(self, channel: str, toggle: bool = False) -> None:
        """
        Switch the viewer to a channel from any control, kept in sync.

        With toggle set, pressing the channel that is already showing returns
        to RGB, the way Nuke's R G B A keys work: tap R to isolate red, tap R
        again to go back to the full picture. The buttons pass toggle too.
        """
        if channel not in CHANNEL_VIEWS:
            return
        current = self.color_panel.channel_combo.currentText()
        if toggle and channel == current and channel != "RGB":
            channel = "RGB"
        # Selecting a colour channel implies you are done inverting alpha.
        if channel != "Alpha" and current == "Alpha":
            if self.action_flip_alpha_view is not None:
                self.action_flip_alpha_view.setChecked(False)
            self.canvas.set_flip_alpha(False)
        self.color_panel.channel_combo.setCurrentText(channel)
        self.color_panel.sync_channel_buttons(channel)

    def _on_note_edited(self, text: str) -> None:
        source = self.current_source
        if source is None:
            return
        self.store.set_note(source.path, self.canvas.frame_number, text)

    def _on_pixel(self, x: int, y: int, values) -> None:
        red, green, blue = values
        self.pixel_label.setText(f"x{x:>5} y{y:>5}   R {red:8.4f}  G {green:8.4f}  B {blue:8.4f}")

    def _on_zoom(self, zoom: float) -> None:
        self.zoom_label.setText(f"zoom {zoom * 100:.0f}%")

    def _refresh_annotation_markers(self) -> None:
        source = self.current_source
        if source is None:
            return
        self.timeline.set_annotated_frames(self.store.annotated_frames(source.path))
        self.canvas.update()

    def undo(self) -> None:
        result = self.store.undo()
        if result and result[0] != SKETCH_SOURCE_KEY:
            self._jump_to_annotation(result)
        self.canvas.update()
        self.sketch_tab.canvas.update()

    def redo(self) -> None:
        result = self.store.redo()
        if result and result[0] != SKETCH_SOURCE_KEY:
            self._jump_to_annotation(result)
        self.canvas.update()
        self.sketch_tab.canvas.update()

    def _jump_to_annotation(self, key) -> None:
        source_key, frame = key
        source = self.current_source
        if source is not None and source.path == source_key:
            self.go_to_frame(frame)

    def clear_annotations(self) -> None:
        if self.tabs.currentIndex() == 1:
            self.sketch_tab.canvas.clear_current()
        else:
            self.canvas.clear_current()

    # -- status -----------------------------------------------------------
    def _update_status(self) -> None:
        source = self.current_source
        if source is None:
            self.info_label.setText("No media loaded")
            self.status.showMessage("Open a shot, a sequence or a movie to start the review.")
            return
        self.info_label.setText(f"{source.summary()}   ·   {source.kind}")
        self.status.showMessage(
            f"{source.name}   ·   {self.store.total_count()} annotation strokes in session"
        )

    def _sync_frame_ui(self) -> None:
        frame = self.canvas.frame_number
        self.timeline.set_current_frame(frame)
        mode = self.timeline.display_mode()
        source = self.current_source
        fps = source.fps if source else 24.0
        self.transport.set_position_text(format_timecode(frame, fps) if mode == "timecode" else str(frame))
        self.transport.set_mode_text(mode)
        if source is not None:
            self.annotation_panel.set_note(self.store.note(source.path, frame))

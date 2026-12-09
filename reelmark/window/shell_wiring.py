"""Keyboard shortcuts and signal wiring for the main window."""

from typing import TYPE_CHECKING

from PySide6 import QtGui

if TYPE_CHECKING:  # pragma: no cover
    pass


class ShellWiringMixin:
    """Keyboard shortcuts and signal wiring for the main window."""

    def _build_shortcuts(self) -> None:
        def shortcut(sequence: str, handler) -> None:
            action = QtGui.QShortcut(QtGui.QKeySequence(sequence), self)
            action.activated.connect(handler)

        shortcut("Space", self.toggle_play)
        shortcut("Right", lambda: self.step(1))
        shortcut("Left", lambda: self.step(-1))
        shortcut("Shift+Right", lambda: self.step(10))
        shortcut("Shift+Left", lambda: self.step(-10))
        shortcut("Ctrl+Right", lambda: self.jump_to_annotation(1))
        shortcut("Ctrl+Left", lambda: self.jump_to_annotation(-1))
        shortcut("Home", lambda: self.go_to_end(False))
        shortcut("End", lambda: self.go_to_end(True))
        shortcut("F", self.canvas.fit_to_window)
        shortcut("1", lambda: self.canvas.set_zoom(1.0))
        shortcut("2", lambda: self.canvas.set_zoom(2.0))
        shortcut("T", self.toggle_display_mode)
        shortcut("I", self.set_in_point)
        shortcut("O", self.set_out_point)
        shortcut("Ctrl+Z", self.undo)
        shortcut("Ctrl+Y", self.redo)
        shortcut("Ctrl+Shift+Z", self.redo)
        # Channel isolation on R G B A, and C for the full colour picture:
        # the industry-standard mapping in RV and Nuke, so muscle memory works.
        shortcut("R", lambda: self.set_channel("Red", toggle=True))
        shortcut("G", lambda: self.set_channel("Green", toggle=True))
        shortcut("B", lambda: self.set_channel("Blue", toggle=True))
        shortcut("A", lambda: self.set_channel("Alpha", toggle=True))
        shortcut("C", lambda: self.set_channel("RGB"))
        # Annotation tools move to their shifted keys, so both sets coexist.
        shortcut("Shift+B", lambda: self.annotation_panel.select_tool("Brush"))
        shortcut("Shift+L", lambda: self.annotation_panel.select_tool("Line"))
        shortcut("Shift+A", lambda: self.annotation_panel.select_tool("Arrow"))
        shortcut("Shift+R", lambda: self.annotation_panel.select_tool("Rectangle"))
        shortcut("Shift+C", lambda: self.annotation_panel.select_tool("Ellipse"))
        shortcut("Shift+X", lambda: self.annotation_panel.select_tool("Text"))
        shortcut("E", lambda: self.annotation_panel.select_tool("Eraser"))
        shortcut("P", lambda: self.annotation_panel.select_tool("Pan"))
        shortcut("Ctrl+Shift+E", lambda: self.color_panel.nudge_exposure(0.25))
        shortcut("Ctrl+Shift+D", lambda: self.color_panel.nudge_exposure(-0.25))
        shortcut("Shift+H", lambda: self.action_flip_h.toggle())
        shortcut("Shift+V", lambda: self.action_flip_v.toggle())
        shortcut("F11", self.toggle_fullscreen)
        shortcut("Escape", self.exit_fullscreen)
        shortcut("Ctrl+K", lambda: self.act_checker.toggle())
        shortcut("Ctrl+G", lambda: self.act_safe.toggle())
        shortcut("Ctrl+L", lambda: self.act_letterbox.toggle())

    def _connect(self) -> None:
        self.action_open.triggered.connect(self.open_media_dialog)
        self.action_open_session.triggered.connect(self.open_session_dialog)
        self.action_save_session.triggered.connect(self.save_session)
        self.action_about.triggered.connect(self.show_about)
        self.action_undo.triggered.connect(self.undo)
        self.action_redo.triggered.connect(self.redo)
        self.action_flip_h.toggled.connect(lambda on: self.canvas.set_flip(horizontal=on))
        self.action_flip_v.toggled.connect(lambda on: self.canvas.set_flip(vertical=on))
        self.action_fullscreen.triggered.connect(self.toggle_fullscreen)
        self.color_panel.channelButtonClicked.connect(lambda channel: self.set_channel(channel, toggle=True))
        self.color_panel.channel_combo.currentTextChanged.connect(self.color_panel.sync_channel_buttons)
        self.act_checker.toggled.connect(self._on_checker_toggled)
        self.act_flip_alpha.toggled.connect(self._on_invert_alpha)
        self.act_safe.toggled.connect(self.canvas.set_safe_area)
        self.act_letterbox.toggled.connect(lambda on: self.canvas.set_letterbox(on))
        self._ratio_group.triggered.connect(
            lambda act: self.canvas.set_letterbox(self.act_letterbox.isChecked(), act.data())
        )
        self.cache_check.toggled.connect(self.set_cache_enabled)
        self.canvas.cache.progress.connect(self._on_cache_progress)
        self.color_panel.config_combo.currentTextChanged.connect(self._on_config_chosen)
        self.compare_panel.settingsChanged.connect(self._on_compare_changed)

        self.new_folder_button.clicked.connect(lambda: self.source_list.create_folder())
        self.add_source_button.clicked.connect(self.open_media_dialog)
        self.remove_source_button.clicked.connect(self.remove_current_source)
        self.source_list.currentRowChanged.connect(self.select_source)

        self.color_panel.paramsChanged.connect(self._on_params_changed)
        self.color_panel.config_button.clicked.connect(self.load_ocio_config)
        self.compare_panel.swap_button.clicked.connect(self._swap_compare)
        self.compare_panel.grade_b_check.toggled.connect(self._on_grade_b_toggled)
        self.color_panel.lut_button.clicked.connect(self.load_lut)
        self.color_panel.lut_clear_button.clicked.connect(self.clear_lut)

        self.annotation_panel.toolChanged.connect(self._on_tool_changed)
        self.annotation_panel.colorChanged.connect(self._on_color_changed)
        self.annotation_panel.widthChanged.connect(self._on_width_changed)
        self.annotation_panel.undoRequested.connect(self.undo)
        self.annotation_panel.redoRequested.connect(self.redo)
        self.annotation_panel.clearRequested.connect(self.clear_annotations)
        self.annotation_panel.noteEdited.connect(self._on_note_edited)

        self.canvas.pixelHovered.connect(self._on_pixel)
        self.canvas.wipeMoved.connect(self.compare_panel.set_wipe)
        self.canvas.cacheStale.connect(self._on_cache_stale)
        self.canvas.ocioFailed.connect(lambda msg: self.status.showMessage(f"LUT/OCIO error: {msg}", 8000))
        self.canvas.zoomChanged.connect(self._on_zoom)
        self.canvas.strokeFinished.connect(self._refresh_annotation_markers)
        self.canvas.textRequested.connect(self._on_text_requested)

        self.sketch_tab.canvas.textRequested.connect(self._on_sketch_text_requested)
        self.sketch_tab.exportRequested.connect(self.export_sketch_page)

        self.timeline.frameChanged.connect(self.go_to_frame)
        self.quality_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.audio.statusChanged.connect(self.audio_label.setText)
        self.audio_check.toggled.connect(self._on_audio_toggled)
        self.volume_slider.valueChanged.connect(lambda value: self.audio.set_volume(value / 100.0))
        self.timeline.scrubStarted.connect(lambda: self.set_playing(False))

        self.transport.playToggled.connect(self.set_playing)
        self.transport.stepRequested.connect(self.step)
        self.transport.gotoRequested.connect(self.go_to_frame)
        self.transport.endRequested.connect(self.go_to_end)
        self.transport.loopModeChanged.connect(self._on_loop_mode)
        self.transport.annotationJumpRequested.connect(self.jump_to_annotation)
        self.transport.fitRequested.connect(self.canvas.fit_to_window)
        self.transport.fpsChanged.connect(self._on_fps_changed)
        self.transport.speedChanged.connect(self._on_speed_changed)
        self.transport.displayModeToggled.connect(self.toggle_display_mode)
        self.transport.inPointRequested.connect(self.set_in_point)
        self.transport.outPointRequested.connect(self.set_out_point)
        self.transport.rangeResetRequested.connect(self.timeline.reset_in_out)

        self.store.changed.connect(lambda *_: self._refresh_annotation_markers())

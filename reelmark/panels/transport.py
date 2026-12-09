"""Transport bar: play, step, loop, speed and frame range."""

from PySide6 import QtCore, QtWidgets

from reelmark.constants import COMMON_FPS
from reelmark.widgets.timeline import parse_time_input


class TransportBar(QtWidgets.QWidget):
    """Playback buttons, frame entry, fps and the frames/timecode switch."""

    playToggled = QtCore.Signal(bool)
    stepRequested = QtCore.Signal(int)
    gotoRequested = QtCore.Signal(int)
    endRequested = QtCore.Signal(bool)  # True for last frame
    loopModeChanged = QtCore.Signal(str)  # off, repeat, pingpong
    fpsChanged = QtCore.Signal(float)

    LOOP_MODES = ("off", "repeat", "pingpong")
    LOOP_GLYPHS = {"off": "\u2192", "repeat": "\u21bb", "pingpong": "\u21c4"}
    LOOP_LABELS = {
        "off": "Play once",
        "repeat": "Loop: repeat",
        "pingpong": "Loop: ping-pong (forward then back)",
    }
    speedChanged = QtCore.Signal(float)
    displayModeToggled = QtCore.Signal()
    inPointRequested = QtCore.Signal()
    outPointRequested = QtCore.Signal()
    rangeResetRequested = QtCore.Signal()
    annotationJumpRequested = QtCore.Signal(int)  # -1 previous, +1 next
    fitRequested = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        def transport_button(text: str, tooltip: str) -> QtWidgets.QPushButton:
            button = QtWidgets.QPushButton(text)
            button.setObjectName("Transport")
            button.setToolTip(tooltip)
            return button

        self.first_button = transport_button("|\u25c0", "First frame (Home)")
        self.previous_button = transport_button("\u25c0", "Previous frame (Left)")
        self.play_button = transport_button("\u25b6", "Play / pause (Space)")
        self.play_button.setCheckable(True)
        self.next_button = transport_button("\u25b6|", "Next frame (Right)")
        self.last_button = transport_button("\u25b6|", "Last frame (End)")
        self.last_button.setText("\u25b6\u25b6|")
        # One button, three states, cycled by clicking. Off plays once, repeat
        # wraps to the start, ping-pong reverses at each end so a shot can be
        # watched forwards then backwards without touching anything.
        self._loop_mode = "repeat"
        self.loop_button = transport_button(self.LOOP_GLYPHS["repeat"], self.LOOP_LABELS["repeat"])

        # Straight to the frames that were actually marked up. Scrubbing for
        # a note you left twenty minutes ago is the slowest part of a review.
        self.previous_note_button = transport_button("\u25c0\u25c6", "Previous annotated frame (Ctrl+Left)")
        self.next_note_button = transport_button("\u25c6\u25b6", "Next annotated frame (Ctrl+Right)")

        for button in (
            self.first_button,
            self.previous_button,
            self.play_button,
            self.next_button,
            self.last_button,
            self.loop_button,
        ):
            layout.addWidget(button)

        layout.addSpacing(6)
        layout.addWidget(self.previous_note_button)
        layout.addWidget(self.next_note_button)

        # F does this too, but a text field swallows the key while it has
        # focus, and after typing a note that is exactly where focus is.
        self.fit_button = transport_button("\u2922", "Fit to window (F)")
        self.fit_button.setToolTip("Reset zoom and pan to fit the window (F)")
        layout.addSpacing(6)
        layout.addWidget(self.fit_button)

        self.frame_edit = QtWidgets.QLineEdit()
        self.frame_edit.setFixedWidth(96)
        self.frame_edit.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.frame_edit.setToolTip("Current position: type a frame number or HH:MM:SS:FF")
        layout.addWidget(self.frame_edit)

        self.mode_button = QtWidgets.QPushButton("Frames")
        self.mode_button.setToolTip("Switch between frames and timecode (T)")
        self.mode_button.setFixedWidth(78)
        layout.addWidget(self.mode_button)

        layout.addSpacing(8)
        layout.addWidget(QtWidgets.QLabel("speed"))
        self.speed_combo = QtWidgets.QComboBox()
        self.speed_combo.addItems(["0.10x", "0.25x", "0.50x", "0.75x", "1x", "1.5x", "2x", "4x", "8x"])
        self.speed_combo.setCurrentText("1x")
        self.speed_combo.setFixedWidth(70)
        self.speed_combo.setToolTip("Retime playback without changing the frame numbers")
        layout.addWidget(self.speed_combo)

        layout.addSpacing(8)
        layout.addWidget(QtWidgets.QLabel("fps"))
        self.fps_combo = QtWidgets.QComboBox()
        self.fps_combo.setEditable(True)
        self.fps_combo.addItems([f"{value:g}" for value in COMMON_FPS])
        self.fps_combo.setCurrentText("24")
        self.fps_combo.setFixedWidth(78)
        layout.addWidget(self.fps_combo)

        layout.addSpacing(8)
        self.in_button = QtWidgets.QPushButton("Set In")
        self.out_button = QtWidgets.QPushButton("Set Out")
        self.reset_range_button = QtWidgets.QPushButton("Full range")
        self.in_button.setToolTip("Set in point at the current frame (I)")
        self.out_button.setToolTip("Set out point at the current frame (O)")
        for button in (self.in_button, self.out_button, self.reset_range_button):
            layout.addWidget(button)

        layout.addStretch(1)

        self.play_button.toggled.connect(self.playToggled.emit)
        self.previous_button.clicked.connect(lambda: self.stepRequested.emit(-1))
        self.next_button.clicked.connect(lambda: self.stepRequested.emit(1))
        self.first_button.clicked.connect(lambda: self.endRequested.emit(False))
        self.last_button.clicked.connect(lambda: self.endRequested.emit(True))
        self.loop_button.clicked.connect(self._cycle_loop_mode)
        self.fit_button.clicked.connect(self.fitRequested.emit)
        self.previous_note_button.clicked.connect(lambda: self.annotationJumpRequested.emit(-1))
        self.next_note_button.clicked.connect(lambda: self.annotationJumpRequested.emit(1))
        self.mode_button.clicked.connect(self.displayModeToggled.emit)
        self.in_button.clicked.connect(self.inPointRequested.emit)
        self.out_button.clicked.connect(self.outPointRequested.emit)
        self.reset_range_button.clicked.connect(self.rangeResetRequested.emit)
        self.fps_combo.currentTextChanged.connect(self._on_fps)
        self.speed_combo.currentTextChanged.connect(self._on_speed)
        self.frame_edit.returnPressed.connect(self._on_frame_entered)

        self._fps = 24.0

    def _on_fps(self, text: str) -> None:
        try:
            value = float(text)
        except ValueError:
            return
        if value > 0:
            self._fps = value
            self.fpsChanged.emit(value)

    def _on_speed(self, text: str) -> None:
        try:
            self.speedChanged.emit(float(text.rstrip("xX")))
        except ValueError:
            pass

    def _on_frame_entered(self) -> None:
        frame = parse_time_input(self.frame_edit.text(), self._fps)
        if frame is not None:
            self.gotoRequested.emit(frame)

    def _cycle_loop_mode(self) -> None:
        index = self.LOOP_MODES.index(self._loop_mode)
        self.set_loop_mode(self.LOOP_MODES[(index + 1) % len(self.LOOP_MODES)])
        self.loopModeChanged.emit(self._loop_mode)

    def set_loop_mode(self, mode: str) -> None:
        if mode not in self.LOOP_MODES:
            mode = "repeat"
        self._loop_mode = mode
        self.loop_button.setText(self.LOOP_GLYPHS[mode])
        self.loop_button.setToolTip(self.LOOP_LABELS[mode])

    def set_playing(self, playing: bool) -> None:
        blocked = self.play_button.blockSignals(True)
        self.play_button.setChecked(playing)
        self.play_button.setText("\u25ae\u25ae" if playing else "\u25b6")
        self.play_button.blockSignals(blocked)

    def set_position_text(self, text: str) -> None:
        if not self.frame_edit.hasFocus():
            self.frame_edit.setText(text)

    def set_mode_text(self, mode: str) -> None:
        self.mode_button.setText("Timecode" if mode == "timecode" else "Frames")

    def set_fps_text(self, fps: float) -> None:
        blocked = self.fps_combo.blockSignals(True)
        self.fps_combo.setCurrentText(f"{fps:g}")
        self.fps_combo.blockSignals(blocked)
        self._fps = fps

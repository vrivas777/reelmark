"""Colour panel: OCIO, LUT, grade and channel controls."""

from typing import Dict

from PySide6 import QtCore, QtWidgets

from reelmark.color.aces_configs import bundled_names
from reelmark.color.ocio import OCIO_QUALITY_MODES, OCIO_QUALITY_OFF, OCIO_QUALITY_ON_PAUSE, ocio_available
from reelmark.color.transfer import GradeParams
from reelmark.constants import CHANNEL_VIEWS, DISPLAY_TRANSFORMS, GRADE_RANGES, INPUT_TRANSFORMS
from reelmark.panels.controls import SliderRow, make_card


class ColorPanel(QtWidgets.QWidget):
    """Exposure, contrast, saturation, gamma, lift, gain and the transforms."""

    paramsChanged = QtCore.Signal()
    channelButtonClicked = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.params = GradeParams()
        self.manager = None
        self._guard = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        card = make_card("Colour")
        card_layout = card.layout()

        self.rows: Dict[str, SliderRow] = {}
        for name, label in [
            ("exposure", "Exposure"),
            ("contrast", "Contrast"),
            ("saturation", "Saturation"),
            ("gamma", "Gamma"),
            ("lift", "Lift"),
            ("gain", "Gain"),
        ]:
            low, high, default = GRADE_RANGES[name]
            row = SliderRow(label, low, high, default)
            row.valueChanged.connect(lambda value, key=name: self._on_value(key, value))
            card_layout.addWidget(row)
            self.rows[name] = row

        transforms = QtWidgets.QGridLayout()
        transforms.setHorizontalSpacing(6)
        transforms.setVerticalSpacing(5)

        self.input_combo = QtWidgets.QComboBox()
        self.input_combo.addItems(INPUT_TRANSFORMS)
        self.display_combo = QtWidgets.QComboBox()
        self.display_combo.addItems(DISPLAY_TRANSFORMS)
        self.channel_combo = QtWidgets.QComboBox()
        self.channel_combo.addItems(CHANNEL_VIEWS)

        transforms.addWidget(QtWidgets.QLabel("Input"), 0, 0)
        transforms.addWidget(self.input_combo, 0, 1)
        transforms.addWidget(QtWidgets.QLabel("Display"), 1, 0)
        transforms.addWidget(self.display_combo, 1, 1)
        transforms.addWidget(QtWidgets.QLabel("Channel"), 2, 0)
        transforms.addWidget(self.channel_combo, 2, 1)
        transforms.setColumnStretch(1, 1)
        card_layout.addLayout(transforms)

        # Colour-coded channel buttons, the way RV and Nuke expose them: each
        # isolates one channel, RGB shows the picture as delivered. Keys R G B
        # A and C mirror these.
        self.channelChanged = self.channel_combo  # alias kept for clarity
        channel_row = QtWidgets.QHBoxLayout()
        channel_row.setSpacing(4)
        self.channel_buttons: Dict[str, QtWidgets.QPushButton] = {}
        button_spec = [
            ("RGB", "RGB", "#d8dee4", "#20262c"),
            ("Red", "R", "#ff5a5a", "#ffffff"),
            ("Green", "G", "#54d17a", "#0e1a12"),
            ("Blue", "B", "#5aa8ff", "#ffffff"),
            ("Alpha", "A", "#f2f2f2", "#20262c"),
        ]
        for channel, glyph, bg, fg in button_spec:
            button = QtWidgets.QPushButton(glyph)
            button.setCheckable(True)
            button.setFixedHeight(24)
            button.setToolTip(f"Show {channel}")
            button.setStyleSheet(
                "QPushButton {"
                f"  background: #23292f; color: {bg};"
                "  border: 1px solid #333b42; border-radius: 3px; font-weight: bold;"
                "}"
                "QPushButton:checked {"
                f"  background: {bg}; color: {fg}; border: 1px solid {bg};"
                "}"
            )
            button.clicked.connect(lambda _checked, c=channel: self.channelButtonClicked.emit(c))
            channel_row.addWidget(button)
            self.channel_buttons[channel] = button
        card_layout.addLayout(channel_row)

        self.reset_button = QtWidgets.QPushButton("Reset grade")
        card_layout.addWidget(self.reset_button)

        layout.addWidget(card)
        card = make_card("OpenColorIO")
        card_layout = card.layout()

        self.config_combo = QtWidgets.QComboBox()
        self.config_combo.addItem("No config")
        for name in bundled_names():
            self.config_combo.addItem(name)
        self.config_combo.addItem("Load from disk...")
        self.config_combo.setToolTip(
            "The ACES studio configs ship inside the application; nothing to install"
        )
        card_layout.addWidget(self.config_combo)

        self.config_button = QtWidgets.QPushButton("Load OCIO config...")
        self.config_label = QtWidgets.QLabel("No config loaded")
        self.config_label.setObjectName("Dim")
        self.config_label.setWordWrap(True)
        card_layout.addWidget(self.config_button)
        card_layout.addWidget(self.config_label)

        ocio_grid = QtWidgets.QGridLayout()
        ocio_grid.setHorizontalSpacing(6)
        ocio_grid.setVerticalSpacing(5)
        self.ocio_input_combo = QtWidgets.QComboBox()
        self.ocio_display_combo = QtWidgets.QComboBox()
        self.ocio_view_combo = QtWidgets.QComboBox()
        self.ocio_quality_combo = QtWidgets.QComboBox()
        self.ocio_quality_combo.addItems(OCIO_QUALITY_MODES)
        self.ocio_quality_combo.setToolTip(
            "An ACES viewing transform costs around 730 ms per frame on the CPU.\n"
            "Stills only keeps playback fast and applies OCIO whenever the\n"
            "picture is stopped, which is when colour is actually judged."
        )
        for row, (label, widget) in enumerate(
            [
                ("Input", self.ocio_input_combo),
                ("Display", self.ocio_display_combo),
                ("View", self.ocio_view_combo),
                ("Apply", self.ocio_quality_combo),
            ]
        ):
            ocio_grid.addWidget(QtWidgets.QLabel(label), row, 0)
            ocio_grid.addWidget(widget, row, 1)
        ocio_grid.setColumnStretch(1, 1)
        card_layout.addLayout(ocio_grid)

        lut_row = QtWidgets.QHBoxLayout()
        self.lut_button = QtWidgets.QPushButton("Load LUT...")
        self.lut_clear_button = QtWidgets.QPushButton("Clear")
        self.lut_inverse_check = QtWidgets.QCheckBox("Inverse")
        lut_row.addWidget(self.lut_button)
        lut_row.addWidget(self.lut_clear_button)
        lut_row.addWidget(self.lut_inverse_check)
        card_layout.addLayout(lut_row)
        self.lut_label = QtWidgets.QLabel("No LUT")
        self.lut_label.setObjectName("Dim")
        self.lut_label.setWordWrap(True)
        card_layout.addWidget(self.lut_label)

        if not ocio_available():
            for widget in (
                self.config_button,
                self.ocio_input_combo,
                self.ocio_display_combo,
                self.ocio_view_combo,
                self.ocio_quality_combo,
                self.lut_button,
                self.lut_clear_button,
                self.lut_inverse_check,
            ):
                widget.setEnabled(False)
            self.config_label.setText("PyOpenColorIO is not installed.\npip install opencolorio")

        self.input_combo.currentTextChanged.connect(lambda text: self._on_transform("input_transform", text))
        self.display_combo.currentTextChanged.connect(
            lambda text: self._on_transform("display_transform", text)
        )
        self.channel_combo.currentTextChanged.connect(lambda text: self._on_transform("channel", text))
        self.reset_button.clicked.connect(self.reset)
        self.ocio_display_combo.currentTextChanged.connect(self._on_display_changed)
        for combo, key in [
            (self.ocio_input_combo, "ocio_input"),
            (self.ocio_view_combo, "ocio_view"),
            (self.ocio_quality_combo, "ocio_quality"),
        ]:
            combo.currentTextChanged.connect(lambda text, name=key: self._on_transform(name, text))
        self.lut_inverse_check.toggled.connect(lambda checked: self._on_flag("lut_inverse", checked))

        layout.addWidget(card)
        layout.addStretch(1)

    def _on_flag(self, key: str, value) -> None:
        if self._guard:
            return
        setattr(self.params, key, value)
        self.paramsChanged.emit()

    def _on_display_changed(self, display: str) -> None:
        """Views belong to a display, so the view list follows it."""
        if self._guard:
            return
        self.params.ocio_display = display
        if self.manager is not None and self.manager.loaded:
            self._guard = True
            self.ocio_view_combo.clear()
            self.ocio_view_combo.addItems(self.manager.views(display))
            self._guard = False
            self.params.ocio_view = self.ocio_view_combo.currentText()
        self.paramsChanged.emit()

    def populate_ocio(self, manager) -> None:
        """Fill the colourspace, display and view lists from a loaded config."""
        self.manager = manager
        if manager is None or not manager.loaded:
            return
        self._guard = True
        self.config_label.setText(f"{manager.name}\n{len(manager.colorspaces())} colourspaces")
        self.ocio_input_combo.clear()
        self.ocio_input_combo.addItems(manager.colorspaces())
        self.ocio_display_combo.clear()
        self.ocio_display_combo.addItems(manager.displays())

        display = manager.default_display()
        self.ocio_display_combo.setCurrentText(display)
        self.ocio_view_combo.clear()
        self.ocio_view_combo.addItems(manager.views(display))
        self.ocio_view_combo.setCurrentText(manager.default_view(display))
        self.ocio_input_combo.setCurrentText(manager.default_input())

        self.params.ocio_input = self.ocio_input_combo.currentText()
        self.params.ocio_display = self.ocio_display_combo.currentText()
        self.params.ocio_view = self.ocio_view_combo.currentText()
        if self.params.ocio_quality == OCIO_QUALITY_OFF:
            self.params.ocio_quality = OCIO_QUALITY_ON_PAUSE
            self.ocio_quality_combo.setCurrentText(OCIO_QUALITY_ON_PAUSE)
        self._guard = False
        self.paramsChanged.emit()

    def set_lut_label(self, text: str) -> None:
        self.lut_label.setText(text)

    def sync_channel_buttons(self, channel: str) -> None:
        """Keep the coloured channel buttons matching the active channel."""
        for name, button in getattr(self, "channel_buttons", {}).items():
            blocked = button.blockSignals(True)
            button.setChecked(name == channel)
            button.blockSignals(blocked)

    def _on_value(self, key: str, value: float) -> None:
        if self._guard:
            return
        setattr(self.params, key, float(value))
        self.paramsChanged.emit()

    def _on_transform(self, key: str, value: str) -> None:
        if self._guard:
            return
        setattr(self.params, key, value)
        self.paramsChanged.emit()

    def set_params(self, params: GradeParams) -> None:
        self.params = params
        self._guard = True
        for name, row in self.rows.items():
            row.set_value(getattr(params, name))
        self.input_combo.setCurrentText(params.input_transform)
        self.display_combo.setCurrentText(params.display_transform)
        self.channel_combo.setCurrentText(params.channel)
        self.sync_channel_buttons(params.channel)
        self._guard = False

    def reset(self) -> None:
        self.params.reset_grade()
        self.set_params(self.params)
        self.paramsChanged.emit()

    def nudge_exposure(self, amount: float) -> None:
        row = self.rows["exposure"]
        row.set_value(row.value() + amount)
        self._on_value("exposure", row.value())

"""A/B compare panel (wipe, difference, B only)."""

from PySide6 import QtCore, QtWidgets

from reelmark.panels.controls import make_card


class ComparePanel(QtWidgets.QWidget):
    """A/B compare: pick a second source and how to show it against the first."""

    settingsChanged = QtCore.Signal()

    MODES = ["Off", "Wipe", "Difference", "B only"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._guard = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        card = make_card("Compare")
        card_layout = card.layout()

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)

        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(self.MODES)
        self.source_combo = QtWidgets.QComboBox()
        self.source_combo.setToolTip("The B side of the comparison")
        self.orientation_combo = QtWidgets.QComboBox()
        self.orientation_combo.addItems(["Vertical", "Horizontal"])
        self.offset_spin = QtWidgets.QSpinBox()
        self.offset_spin.setRange(-100000, 100000)
        self.offset_spin.setToolTip(
            "Frame offset applied to B, for lining up takes that do not start together"
        )

        for row, (label, widget) in enumerate(
            [
                ("Mode", self.mode_combo),
                ("B source", self.source_combo),
                ("Wipe", self.orientation_combo),
                ("B offset", self.offset_spin),
            ]
        ):
            grid.addWidget(QtWidgets.QLabel(label), row, 0)
            grid.addWidget(widget, row, 1)
        grid.setColumnStretch(1, 1)
        card_layout.addLayout(grid)

        self.wipe_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.wipe_slider.setRange(0, 1000)
        self.wipe_slider.setValue(500)
        self.wipe_slider.setToolTip("Wipe position; the line can also be dragged in the viewer")
        card_layout.addWidget(self.wipe_slider)

        self.swap_button = QtWidgets.QPushButton("Swap A and B")
        card_layout.addWidget(self.swap_button)

        self.grade_b_check = QtWidgets.QCheckBox("Grade B in the Colour tab")
        self.grade_b_check.setToolTip(
            "While on, the Colour sliders adjust the B (compare) clip instead\n"
            "of A, so both sides can be matched without switching source."
        )
        card_layout.addWidget(self.grade_b_check)

        hint = QtWidgets.QLabel(
            "B keeps its own grade, so two versions can be judged against each "
            "other without touching either one."
        )
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        card_layout.addWidget(hint)

        layout.addWidget(card)
        layout.addStretch(1)

        for widget in (self.mode_combo, self.source_combo, self.orientation_combo):
            widget.currentIndexChanged.connect(self._emit)
        self.offset_spin.valueChanged.connect(self._emit)
        self.wipe_slider.valueChanged.connect(self._emit)

    def _emit(self, *_args) -> None:
        if not self._guard:
            self.settingsChanged.emit()

    def set_sources(self, names) -> None:
        """Refresh the B list, keeping the current pick where possible."""
        previous = self.source_combo.currentText()
        self._guard = True
        self.source_combo.clear()
        self.source_combo.addItems(names)
        index = self.source_combo.findText(previous)
        self.source_combo.setCurrentIndex(max(0, index))
        self._guard = False

    @property
    def mode(self) -> str:
        return self.mode_combo.currentText()

    @property
    def wipe(self) -> float:
        return self.wipe_slider.value() / 1000.0

    def set_wipe(self, value: float) -> None:
        self._guard = True
        self.wipe_slider.setValue(int(round(value * 1000)))
        self._guard = False

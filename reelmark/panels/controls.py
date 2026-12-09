"""Small reusable slider widgets."""

from PySide6 import QtCore, QtWidgets


class ResetSlider(QtWidgets.QSlider):
    """Slider that emits a reset request when double clicked."""

    resetRequested = QtCore.Signal()

    def mouseDoubleClickEvent(self, event) -> None:
        self.resetRequested.emit()
        event.accept()


class SliderRow(QtWidgets.QWidget):
    """A grade control: label, slider and numeric box kept in sync."""

    valueChanged = QtCore.Signal(float)

    STEPS = 1000

    def __init__(self, label: str, low: float, high: float, default: float, parent=None):
        super().__init__(parent)
        self._low, self._high, self._default = low, high, default
        self._guard = False

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.label = QtWidgets.QLabel(label)
        self.label.setFixedWidth(66)
        self.slider = ResetSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.STEPS)
        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setRange(low, high)
        self.spin.setDecimals(3)
        self.spin.setSingleStep((high - low) / 100.0)
        self.spin.setFixedWidth(74)
        self.spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)

        layout.addWidget(self.label)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.spin)

        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.slider.resetRequested.connect(self._reset)
        self.set_value(default)
        self.setToolTip(f"{label}  ·  double click the slider to reset")

    def _reset(self) -> None:
        self.set_value(self._default)
        self.valueChanged.emit(self._default)

    def _to_slider(self, value: float) -> int:
        span = self._high - self._low
        return int(round((value - self._low) / span * self.STEPS)) if span else 0

    def _from_slider(self, position: int) -> None:
        if self._guard:
            return
        value = self._low + (position / self.STEPS) * (self._high - self._low)
        self._guard = True
        self.spin.setValue(value)
        self._guard = False
        self.valueChanged.emit(value)

    def _from_spin(self, value: float) -> None:
        if self._guard:
            return
        self._guard = True
        self.slider.setValue(self._to_slider(value))
        self._guard = False
        self.valueChanged.emit(value)

    def value(self) -> float:
        return self.spin.value()

    def set_value(self, value: float) -> None:
        self._guard = True
        self.spin.setValue(value)
        self.slider.setValue(self._to_slider(value))
        self._guard = False

    def reset(self) -> None:
        self.set_value(self._default)


def make_card(title: str = "") -> QtWidgets.QFrame:
    card = QtWidgets.QFrame()
    card.setObjectName("Card")
    layout = QtWidgets.QVBoxLayout(card)
    layout.setContentsMargins(12, 10, 12, 12)
    layout.setSpacing(7)
    if title:
        label = QtWidgets.QLabel(title.upper())
        label.setObjectName("SectionTitle")
        layout.addWidget(label)
    return card

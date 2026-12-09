"""Annotation panel: tools, colours, notes and markers."""

from PySide6 import QtCore, QtWidgets

from reelmark.constants import (
    ANNOTATION_COLORS,
    ANNOTATION_TOOLS,
    BRUSH_WIDTH_RANGE,
    DEFAULT_ANNOTATION_COLOR,
    DEFAULT_BRUSH_WIDTH,
)
from reelmark.panels.controls import make_card
from reelmark.theme import COLOR_ACCENT


class AnnotationPanel(QtWidgets.QWidget):
    """Tool, colour, width, undo and the per-frame note."""

    toolChanged = QtCore.Signal(str)
    colorChanged = QtCore.Signal(str)
    widthChanged = QtCore.Signal(float)
    undoRequested = QtCore.Signal()
    redoRequested = QtCore.Signal()
    clearRequested = QtCore.Signal()
    noteEdited = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        card = make_card("Annotation")
        card_layout = card.layout()

        tools = QtWidgets.QGridLayout()
        tools.setSpacing(4)
        self.tool_group = QtWidgets.QButtonGroup(self)
        self.tool_group.setExclusive(True)
        for index, name in enumerate(ANNOTATION_TOOLS):
            button = QtWidgets.QPushButton(name)
            button.setCheckable(True)
            button.setChecked(name == "Brush")
            self.tool_group.addButton(button, index)
            tools.addWidget(button, index // 2, index % 2)
        pan_button = QtWidgets.QPushButton("Pan")
        pan_button.setCheckable(True)
        self.tool_group.addButton(pan_button, len(ANNOTATION_TOOLS))
        tools.addWidget(pan_button, len(ANNOTATION_TOOLS) // 2, len(ANNOTATION_TOOLS) % 2)
        card_layout.addLayout(tools)
        self.tool_group.idClicked.connect(self._on_tool)

        swatches = QtWidgets.QHBoxLayout()
        swatches.setSpacing(4)
        self.color_group = QtWidgets.QButtonGroup(self)
        for index, color in enumerate(ANNOTATION_COLORS):
            button = QtWidgets.QPushButton()
            button.setCheckable(True)
            button.setFixedSize(22, 22)
            button.setStyleSheet(
                f"QPushButton {{ background-color: {color}; border: 1px solid #2b323a;"
                f" border-radius: 11px; }}"
                f"QPushButton:checked {{ border: 2px solid {COLOR_ACCENT}; }}"
            )
            button.setChecked(color == DEFAULT_ANNOTATION_COLOR)
            self.color_group.addButton(button, index)
            swatches.addWidget(button)
        swatches.addStretch(1)
        card_layout.addLayout(swatches)
        self.color_group.idClicked.connect(lambda index: self.colorChanged.emit(ANNOTATION_COLORS[index]))

        width_row = QtWidgets.QHBoxLayout()
        width_row.addWidget(QtWidgets.QLabel("Width"))
        self.width_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.width_slider.setRange(int(BRUSH_WIDTH_RANGE[0]), int(BRUSH_WIDTH_RANGE[1]))
        self.width_slider.setValue(int(DEFAULT_BRUSH_WIDTH))
        self.width_label = QtWidgets.QLabel(str(int(DEFAULT_BRUSH_WIDTH)))
        self.width_label.setFixedWidth(22)
        width_row.addWidget(self.width_slider, 1)
        width_row.addWidget(self.width_label)
        card_layout.addLayout(width_row)
        self.width_slider.valueChanged.connect(self._on_width)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(4)
        self.undo_button = QtWidgets.QPushButton("Undo")
        self.redo_button = QtWidgets.QPushButton("Redo")
        self.clear_button = QtWidgets.QPushButton("Clear")
        buttons.addWidget(self.undo_button)
        buttons.addWidget(self.redo_button)
        buttons.addWidget(self.clear_button)
        card_layout.addLayout(buttons)
        self.undo_button.clicked.connect(self.undoRequested.emit)
        self.redo_button.clicked.connect(self.redoRequested.emit)
        self.clear_button.clicked.connect(self.clearRequested.emit)

        note_label = QtWidgets.QLabel("NOTE FOR THIS FRAME")
        note_label.setObjectName("SectionTitle")
        card_layout.addWidget(note_label)
        self.note_edit = QtWidgets.QPlainTextEdit()
        self.note_edit.setFixedHeight(70)
        self.note_edit.setPlaceholderText("Typed note attached to this frame...")
        card_layout.addWidget(self.note_edit)
        self.note_edit.textChanged.connect(lambda: self.noteEdited.emit(self.note_edit.toPlainText()))

        layout.addWidget(card)
        layout.addStretch(1)

    def _on_tool(self, index: int) -> None:
        names = ANNOTATION_TOOLS + ["Pan"]
        if 0 <= index < len(names):
            self.toolChanged.emit(names[index])

    def _on_width(self, value: int) -> None:
        self.width_label.setText(str(value))
        self.widthChanged.emit(float(value))

    def select_tool(self, name: str) -> None:
        names = ANNOTATION_TOOLS + ["Pan"]
        if name in names:
            button = self.tool_group.button(names.index(name))
            if button:
                button.setChecked(True)
            self.toolChanged.emit(name)

    def set_note(self, text: str) -> None:
        blocked = self.note_edit.blockSignals(True)
        self.note_edit.setPlainText(text)
        self.note_edit.blockSignals(blocked)

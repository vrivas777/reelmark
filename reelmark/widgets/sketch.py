"""Blank sketch pad for drawing ideas outside the frame."""

from PySide6 import QtCore, QtGui, QtWidgets

from reelmark.annotations.painting import paint_strokes
from reelmark.annotations.store import AnnotationStore
from reelmark.theme import COLOR_BORDER, COLOR_TEXT_DIM
from reelmark.widgets.canvas.image_canvas import EXPORT_WIDTH, PAGE_ASPECT, SKETCH_SOURCE_KEY
from reelmark.widgets.draw_surface import DrawSurface


class SketchCanvas(DrawSurface):
    """One blank page at a time, drawn with the shared annotation tools."""

    BACKGROUNDS = ["Dark", "White", "Grid"]

    def __init__(self, store: AnnotationStore, parent=None):
        super().__init__(store, parent)
        self.page = 0
        self.background = "Dark"
        self.setMinimumSize(320, 200)
        self.setAutoFillBackground(True)

    def annotation_key(self):
        return (SKETCH_SOURCE_KEY, self.page)

    def canvas_rect(self) -> QtCore.QRectF:
        margin = 14.0
        available_width = max(1.0, self.width() - 2 * margin)
        available_height = max(1.0, self.height() - 2 * margin)
        width = available_width
        height = width / PAGE_ASPECT
        if height > available_height:
            height = available_height
            width = height * PAGE_ASPECT
        return QtCore.QRectF((self.width() - width) / 2.0, (self.height() - height) / 2.0, width, height)

    def set_page(self, page: int) -> None:
        self.page = max(0, int(page))
        self.update()

    def page_count(self) -> int:
        pages = [frame for key, frame in self.store.all_annotated() if key == SKETCH_SOURCE_KEY]
        return max(pages) + 1 if pages else 1

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#0d0f12"))
        rect = self.canvas_rect()

        if self.background == "White":
            painter.fillRect(rect, QtGui.QColor("#f5f4f1"))
        else:
            painter.fillRect(rect, QtGui.QColor("#16191d"))

        if self.background == "Grid":
            self._paint_grid(painter, rect)

        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_BORDER), 1))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

        self.paint_annotation_layer(painter)

        painter.setPen(QtGui.QPen(QtGui.QColor(COLOR_TEXT_DIM)))
        painter.drawText(
            QtCore.QPointF(rect.x(), rect.y() - 6), f"Page {self.page + 1} of {self.page_count()}"
        )
        painter.end()

    def _paint_grid(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        step = rect.width() / 32.0
        painter.setPen(QtGui.QPen(QtGui.QColor("#232830"), 1))
        x = rect.x()
        while x < rect.right():
            painter.drawLine(QtCore.QPointF(x, rect.top()), QtCore.QPointF(x, rect.bottom()))
            x += step
        y = rect.y()
        while y < rect.bottom():
            painter.drawLine(QtCore.QPointF(rect.left(), y), QtCore.QPointF(rect.right(), y))
            y += step

    # -- interaction ------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        if self.tool == "Eraser":
            self.erase_at(event.position())
        else:
            self.begin_stroke(event.position())

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            if self.tool == "Eraser":
                self.erase_at(event.position())
            else:
                self.continue_stroke(event.position())

    def mouseReleaseEvent(self, event) -> None:
        self.end_stroke()

    # -- export -----------------------------------------------------------
    def export_page_image(self) -> QtGui.QImage:
        """Render the current page at 1920x1080 for saving or sending."""
        height = int(EXPORT_WIDTH / PAGE_ASPECT)
        image = QtGui.QImage(EXPORT_WIDTH, height, QtGui.QImage.Format.Format_RGB888)
        image.fill(QtGui.QColor("#f5f4f1" if self.background == "White" else "#16191d"))
        painter = QtGui.QPainter(image)
        rect = QtCore.QRectF(0, 0, EXPORT_WIDTH, height)
        if self.background == "Grid":
            self._paint_grid(painter, rect)
        paint_strokes(painter, self.current_strokes(), rect, scale_hint=EXPORT_WIDTH)
        painter.end()
        return image


class SketchTab(QtWidgets.QWidget):
    """Sketch canvas plus its page controls."""

    exportRequested = QtCore.Signal()

    def __init__(self, store: AnnotationStore, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.canvas = SketchCanvas(store)
        layout.addWidget(self.canvas, 1)

        controls = QtWidgets.QHBoxLayout()
        controls.setSpacing(6)

        self.previous_button = QtWidgets.QPushButton("Previous page")
        self.next_button = QtWidgets.QPushButton("Next page")
        self.add_button = QtWidgets.QPushButton("New page")
        self.clear_button = QtWidgets.QPushButton("Clear page")
        self.export_button = QtWidgets.QPushButton("Export page (PNG)")
        self.background_combo = QtWidgets.QComboBox()
        self.background_combo.addItems(SketchCanvas.BACKGROUNDS)

        self.page_label = QtWidgets.QLabel("Page 1")
        self.page_label.setObjectName("Dim")

        controls.addWidget(self.previous_button)
        controls.addWidget(self.next_button)
        controls.addWidget(self.add_button)
        controls.addWidget(self.page_label)
        controls.addStretch(1)
        controls.addWidget(QtWidgets.QLabel("Background"))
        controls.addWidget(self.background_combo)
        controls.addWidget(self.clear_button)
        controls.addWidget(self.export_button)
        layout.addLayout(controls)

        self.previous_button.clicked.connect(lambda: self.go_to(self.canvas.page - 1))
        self.next_button.clicked.connect(lambda: self.go_to(self.canvas.page + 1))
        self.add_button.clicked.connect(self.new_page)
        self.clear_button.clicked.connect(self.canvas.clear_current)
        self.export_button.clicked.connect(self.exportRequested.emit)
        self.background_combo.currentTextChanged.connect(self._set_background)
        self._refresh_label()

    def _set_background(self, name: str) -> None:
        self.canvas.background = name
        self.canvas.update()

    def go_to(self, page: int) -> None:
        self.canvas.set_page(max(0, page))
        self._refresh_label()

    def new_page(self) -> None:
        self.go_to(self.canvas.page_count())

    def _refresh_label(self) -> None:
        self.page_label.setText(f"Page {self.canvas.page + 1} of {self.canvas.page_count()}")

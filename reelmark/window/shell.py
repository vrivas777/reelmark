"""Main window construction."""

from typing import Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from reelmark.annotations.store import AnnotationStore
from reelmark.color.ocio import OcioManager
from reelmark.color.transfer import GradeParams
from reelmark.constants import APP_NAME, APP_VERSION
from reelmark.gpu.session import GpuSession
from reelmark.media.sources import MediaSource
from reelmark.panels.annotation_panel import AnnotationPanel
from reelmark.panels.color_panel import ColorPanel
from reelmark.panels.compare_panel import ComparePanel
from reelmark.panels.controls import make_card
from reelmark.panels.source_tree import SourceTree
from reelmark.panels.transport import TransportBar
from reelmark.review.audio import AudioTrack
from reelmark.review.identity import ReviewUser
from reelmark.widgets.canvas.image_canvas import ImageCanvas
from reelmark.widgets.sketch import SketchTab
from reelmark.widgets.timeline import TimelineWidget
from reelmark.window.shell_color import ShellColorMixin
from reelmark.window.shell_media import ShellMediaMixin
from reelmark.window.shell_tools import ShellToolsMixin
from reelmark.window.shell_wiring import ShellWiringMixin


class ViewerShell(ShellWiringMixin, ShellMediaMixin, ShellColorMixin, ShellToolsMixin, QtWidgets.QMainWindow):
    """Window construction, media handling and panel wiring."""

    def __init__(self, paths: Optional[List[str]] = None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1600, 980)
        self.setAcceptDrops(True)

        self.store = AnnotationStore(self)
        self.user = ReviewUser.load()
        self.store.set_author(self.user.name, self.user.role)
        self.audio = AudioTrack(self)
        self.ocio = OcioManager()
        self.gpu = GpuSession()
        self.sources: List[MediaSource] = []
        self.grades: Dict[str, GradeParams] = {}
        self.session_path = ""

        self._playing = False
        self._play_direction = 1  # +1 forward, -1 on the reverse ping-pong leg
        self._play_start_time = 0.0
        self._play_start_frame = 0
        self._loop_mode = "repeat"
        self._speed = 1.0

        self._build_ui()
        self._build_shortcuts()
        self._connect()

        # The checkbox starts checked, and `toggled` does not fire for a state
        # that is already set, so the canvas is told explicitly. Without this
        # the cache looks enabled and does nothing.
        self.canvas.cache_enabled = self.cache_check.isChecked()

        if paths:
            self.open_paths(paths)
        self._update_status()

    # -- construction -----------------------------------------------------
    def _build_ui(self) -> None:
        toolbar = QtWidgets.QToolBar("Main")
        self.toolbar = toolbar
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        brand = QtWidgets.QLabel("  REELMARK   ")
        brand.setObjectName("AppTitle")
        toolbar.addWidget(brand)

        self.action_open = QtGui.QAction("Open Media", self)
        self.action_open.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        toolbar.addAction(self.action_open)

        self.action_open_session = QtGui.QAction("Open Session", self)
        toolbar.addAction(self.action_open_session)
        self.action_save_session = QtGui.QAction("Save Session", self)
        self.action_save_session.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        toolbar.addAction(self.action_save_session)

        toolbar.addSeparator()

        export_button = QtWidgets.QToolButton()
        export_button.setText("Export")
        export_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        export_menu = QtWidgets.QMenu(export_button)
        export_menu.addAction("Current frame with annotations (PNG)", self.export_current_frame)
        export_menu.addAction("All annotated frames (folder)", self.export_annotated_frames)
        export_menu.addAction("Review PDF with notes", self.export_annotated_pdf)
        export_menu.addAction("Sketch page (PNG)", self.export_sketch_page)
        export_menu.addSeparator()
        export_menu.addAction("Review notes (CSV)", self.export_notes)
        export_button.setMenu(export_menu)
        toolbar.addWidget(export_button)

        toolbar.addSeparator()

        self.cache_check = QtWidgets.QCheckBox("Cache")
        self.cache_check.setChecked(True)
        self.cache_check.setToolTip(
            "Fill memory with finished frames ahead of the playhead.\n"
            "This is what makes a 4K sequence play in real time."
        )
        toolbar.addWidget(self.cache_check)
        self.cache_label = QtWidgets.QLabel("")
        self.cache_label.setObjectName("Dim")
        toolbar.addWidget(self.cache_label)
        self.quality_combo = QtWidgets.QComboBox()
        self.quality_combo.addItem("Auto", 0)
        self.quality_combo.addItem("Full res", -1)
        for width in (2560, 1920, 1280, 960):
            self.quality_combo.addItem(f"{width} wide", width)
        self.quality_combo.setToolTip(
            "Resolution the cache holds.\n\n"
            "Auto  -  fits the WHOLE clip in memory. Use this for smooth\n"
            "        playback; the cache always finishes.\n"
            "Full res  -  sharpest, but a long 4K clip will not fit in RAM,\n"
            "        so the cache stops partway and the rest decodes live.\n"
            "        Best for inspecting a few frames up close, not playback.\n"
            "2560/1920/1280/960  -  a fixed width, if you want to force one."
        )
        toolbar.addWidget(self.quality_combo)

        toolbar.addSeparator()
        self.user_button = QtWidgets.QToolButton()
        self.user_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.user_button.setToolTip("Who the feedback is coming from")
        user_menu = QtWidgets.QMenu(self.user_button)
        user_menu.addAction("Switch user...", self.prompt_for_user)
        user_menu.addAction("Sign out", self.sign_out)
        self.user_button.setMenu(user_menu)
        toolbar.addWidget(self.user_button)

        toolbar.addSeparator()
        self.audio_check = QtWidgets.QCheckBox("Audio")
        self.audio_check.setChecked(True)
        self.audio_check.setToolTip("Play the sound track alongside the picture.")
        toolbar.addWidget(self.audio_check)
        self.volume_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setFixedWidth(90)
        self.volume_slider.setToolTip("Volume")
        toolbar.addWidget(self.volume_slider)
        self.audio_label = QtWidgets.QLabel("")
        self.audio_label.setObjectName("Dim")
        toolbar.addWidget(self.audio_label)

        # The shader backend is deliberately absent. It uploaded every frame
        # to the card and read it straight back over the bus, which cost more
        # than the table lookup it replaced, and the Qt OpenGL bindings took
        # the whole process down often enough that no result was worth it. The
        # grade is a lookup into a 64 KB table; the CPU wins that outright.

        toolbar.addSeparator()
        # Undo and redo, always reachable, matching the arrows every review
        # tool keeps in easy reach rather than buried in a panel.
        self.action_undo = QtGui.QAction("\u21b6", self)
        self.action_undo.seticonText = None
        self.action_undo.setToolTip("Undo annotation (Ctrl+Z)")
        self.action_redo = QtGui.QAction("\u21b7", self)
        self.action_redo.setToolTip("Redo annotation (Ctrl+Y)")
        toolbar.addAction(self.action_undo)
        toolbar.addAction(self.action_redo)

        toolbar.addSeparator()
        self.action_flip_h = QtGui.QAction("Flip", self)
        self.action_flip_h.setCheckable(True)
        self.action_flip_h.setToolTip("Mirror left/right (Shift+H)")
        self.action_flip_v = QtGui.QAction("Flop", self)
        self.action_flip_v.setCheckable(True)
        self.action_flip_v.setToolTip("Mirror top/bottom (Shift+V)")
        toolbar.addAction(self.action_flip_h)
        toolbar.addAction(self.action_flip_v)

        toolbar.addSeparator()
        self.view_button = QtWidgets.QToolButton()
        self.view_button.setText("View")
        self.view_button.setToolTip("Checkerboard, guides and alpha view")
        self.view_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        view_menu = QtWidgets.QMenu(self.view_button)

        self.act_checker = view_menu.addAction("Checkerboard (transparency)")
        self.act_checker.setCheckable(True)
        self.act_flip_alpha = view_menu.addAction("Invert alpha")
        self.action_flip_alpha_view = self.act_flip_alpha
        self.act_flip_alpha.setCheckable(True)
        view_menu.addSeparator()
        self.act_safe = view_menu.addAction("Safe area guides")
        self.act_safe.setCheckable(True)
        self.act_letterbox = view_menu.addAction("Letterbox mask")
        self.act_letterbox.setCheckable(True)

        ratio_menu = view_menu.addMenu("Letterbox ratio")
        self._ratio_group = QtGui.QActionGroup(self)
        for label, value in (
            ("2.39 : 1", 2.39),
            ("2.35 : 1", 2.35),
            ("1.85 : 1", 1.85),
            ("16 : 9", 16 / 9),
            ("4 : 3", 4 / 3),
            ("1 : 1", 1.0),
        ):
            act = ratio_menu.addAction(label)
            act.setCheckable(True)
            act.setData(value)
            if abs(value - 2.39) < 0.01:
                act.setChecked(True)
            self._ratio_group.addAction(act)

        self.view_button.setMenu(view_menu)
        toolbar.addWidget(self.view_button)

        self.action_fullscreen = QtGui.QAction("Full screen", self)
        self.action_fullscreen.setToolTip("Presentation mode: hide the panels and fill the screen (F11)")
        toolbar.addAction(self.action_fullscreen)

        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        self.action_about = QtGui.QAction("About", self)
        toolbar.addAction(self.action_about)

        # Centre: viewer and sketch tabs.
        self.tabs = QtWidgets.QTabWidget()

        viewer_widget = QtWidgets.QWidget()
        viewer_layout = QtWidgets.QVBoxLayout(viewer_widget)
        viewer_layout.setContentsMargins(8, 8, 8, 8)
        viewer_layout.setSpacing(8)

        self.canvas = ImageCanvas(self.store)
        self.timeline = TimelineWidget()
        self.transport = TransportBar()
        viewer_layout.addWidget(self.canvas, 1)
        viewer_layout.addWidget(self.timeline)
        viewer_layout.addWidget(self.transport)
        self.tabs.addTab(viewer_widget, "Viewer")

        self.sketch_tab = SketchTab(self.store)
        sketch_wrapper = QtWidgets.QWidget()
        sketch_layout = QtWidgets.QVBoxLayout(sketch_wrapper)
        sketch_layout.setContentsMargins(8, 8, 8, 8)
        sketch_layout.addWidget(self.sketch_tab)
        self.tabs.addTab(sketch_wrapper, "Sketch")

        # Right side panels.
        side = QtWidgets.QWidget()
        self.side_panel = side
        side.setFixedWidth(330)
        side_layout = QtWidgets.QVBoxLayout(side)
        side_layout.setContentsMargins(0, 8, 8, 8)
        side_layout.setSpacing(8)

        sources_card = make_card("Sources")
        self.source_list = SourceTree()
        self.source_list.setFixedHeight(180)
        sources_card.layout().addWidget(self.source_list)
        source_buttons = QtWidgets.QHBoxLayout()
        self.add_source_button = QtWidgets.QPushButton("Add")
        self.new_folder_button = QtWidgets.QPushButton("New Folder")
        self.new_folder_button.setToolTip(
            "New folder inside the selected one.\nRight-click the list for a top-level folder."
        )
        self.remove_source_button = QtWidgets.QPushButton("Remove")
        source_buttons.addWidget(self.add_source_button)
        source_buttons.addWidget(self.new_folder_button)
        source_buttons.addWidget(self.remove_source_button)
        sources_card.layout().addLayout(source_buttons)
        hint = QtWidgets.QLabel(
            "Drag to organise · double-click to rename · right-click for top-level folders"
        )
        hint.setWordWrap(True)
        hint.setObjectName("Dim")
        sources_card.layout().addWidget(hint)
        side_layout.addWidget(sources_card)

        self.side_tabs = QtWidgets.QTabWidget()
        self.color_panel = ColorPanel()
        self.annotation_panel = AnnotationPanel()
        colour_scroll = QtWidgets.QScrollArea()
        colour_scroll.setWidget(self.color_panel)
        colour_scroll.setWidgetResizable(True)
        colour_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.side_tabs.addTab(colour_scroll, "Colour")
        self.side_tabs.addTab(self.annotation_panel, "Annotate")
        self.compare_panel = ComparePanel()
        self.side_tabs.addTab(self.compare_panel, "Compare")
        side_layout.addWidget(self.side_tabs, 1)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        splitter.addWidget(self.tabs)
        splitter.addWidget(side)
        splitter.setStretchFactor(0, 1)
        splitter.setCollapsible(1, False)
        self.setCentralWidget(splitter)

        # Status bar readouts.
        self.status = self.statusBar()
        self.info_label = QtWidgets.QLabel("")
        self.pixel_label = QtWidgets.QLabel("")
        self.pixel_label.setObjectName("Mono")
        self.zoom_label = QtWidgets.QLabel("")
        for widget in (self.pixel_label, self.zoom_label, self.info_label):
            self.status.addPermanentWidget(widget)

        self._play_timer = QtCore.QTimer(self)
        self._play_timer.timeout.connect(self._on_play_tick)

"""Application-wide Qt stylesheet."""

COLOR_BG = "#101215"


COLOR_PANEL = "#181b20"


COLOR_PANEL_ALT = "#1f242a"


COLOR_BORDER = "#2b323a"


COLOR_TEXT = "#e6e9ee"


COLOR_TEXT_DIM = "#98a1ab"


COLOR_ACCENT = "#3fc8c3"


COLOR_ACCENT_DARK = "#2b8f8c"


COLOR_VIEWER_BG = "#0a0b0d"


STYLESHEET = f"""
QWidget {{
    background-color: {COLOR_BG};
    color: {COLOR_TEXT};
    font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif;
    font-size: 12px;
}}
QFrame#Card {{
    background-color: {COLOR_PANEL};
    border: 1px solid {COLOR_BORDER};
    border-radius: 8px;
}}
QLabel#AppTitle {{
    font-size: 14px;
    font-weight: 600;
    color: {COLOR_ACCENT};
    letter-spacing: 1.4px;
}}
QLabel#SectionTitle {{
    font-size: 10px;
    font-weight: 600;
    color: {COLOR_TEXT_DIM};
    letter-spacing: 1.4px;
}}
QLabel#Dim {{ color: {COLOR_TEXT_DIM}; }}
QLabel#Mono {{
    font-family: "Consolas", "DejaVu Sans Mono", monospace;
    color: {COLOR_TEXT};
}}
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {COLOR_PANEL_ALT};
    border: 1px solid {COLOR_BORDER};
    border-radius: 5px;
    padding: 4px 7px;
    selection-background-color: {COLOR_ACCENT_DARK};
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QDoubleSpinBox:focus {{
    border: 1px solid {COLOR_ACCENT};
}}
QComboBox::drop-down {{ border: none; width: 16px; }}
QComboBox QAbstractItemView {{
    background-color: {COLOR_PANEL_ALT};
    border: 1px solid {COLOR_BORDER};
    selection-background-color: {COLOR_ACCENT_DARK};
    outline: none;
}}
QAbstractItemView QLineEdit, QAbstractItemView QComboBox {{
    padding: 0px 4px;
    margin: 0px;
    min-height: 0px;
}}
QPushButton {{
    background-color: {COLOR_PANEL_ALT};
    border: 1px solid {COLOR_BORDER};
    border-radius: 5px;
    padding: 5px 10px;
}}
QPushButton:hover {{ border: 1px solid {COLOR_ACCENT}; color: {COLOR_ACCENT}; }}
QPushButton:pressed {{ background-color: {COLOR_ACCENT_DARK}; color: #0d0f12; }}
QPushButton:checked {{
    background-color: {COLOR_ACCENT_DARK};
    border: 1px solid {COLOR_ACCENT};
    color: #0d0f12;
    font-weight: 600;
}}
QPushButton:disabled {{ color: #59616b; border: 1px solid #232830; }}
QPushButton#Transport {{
    font-size: 14px;
    padding: 4px 10px;
    min-width: 34px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {COLOR_PANEL_ALT};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {COLOR_ACCENT};
    width: 12px;
    height: 12px;
    margin: -5px 0;
    border-radius: 6px;
}}
QSlider::handle:horizontal:hover {{ background: #5fe0db; }}
QSlider::sub-page:horizontal {{ background: {COLOR_ACCENT_DARK}; border-radius: 2px; }}
QTreeWidget, QListWidget, QTableWidget {{
    background-color: {COLOR_PANEL};
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    alternate-background-color: #1c2026;
    outline: none;
}}
QListWidget::item {{ padding: 5px 6px; border-radius: 4px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {COLOR_ACCENT_DARK};
    color: #0d0f12;
}}
QHeaderView::section {{
    background-color: {COLOR_PANEL_ALT};
    color: {COLOR_TEXT_DIM};
    border: none;
    border-bottom: 1px solid {COLOR_BORDER};
    padding: 5px 7px;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QTabWidget::pane {{ border: 1px solid {COLOR_BORDER}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{
    background: transparent;
    color: {COLOR_TEXT_DIM};
    padding: 7px 16px;
    border: 1px solid transparent;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
    letter-spacing: 0.6px;
}}
QTabBar::tab:selected {{
    color: {COLOR_ACCENT};
    border: 1px solid {COLOR_BORDER};
    border-bottom: 1px solid {COLOR_BG};
    background: {COLOR_PANEL};
}}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #333a42; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {COLOR_ACCENT_DARK}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #333a42; border-radius: 5px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; width: 0px; }}
QSplitter::handle {{ background-color: {COLOR_BORDER}; }}
QSplitter::handle:horizontal {{ width: 3px; }}
QSplitter::handle:vertical {{ height: 3px; }}
QStatusBar {{ color: {COLOR_TEXT_DIM}; border-top: 1px solid {COLOR_BORDER}; }}
QToolBar {{
    background: {COLOR_PANEL};
    border-bottom: 1px solid {COLOR_BORDER};
    spacing: 5px;
    padding: 5px;
}}
QMenu {{ background-color: {COLOR_PANEL_ALT}; border: 1px solid {COLOR_BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 20px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {COLOR_ACCENT_DARK}; color: #0d0f12; }}
QCheckBox {{ spacing: 6px; }}
QGroupBox {{
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    margin-top: 14px;
    padding-top: 8px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    color: {COLOR_TEXT_DIM};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1.2px;
}}
QToolTip {{
    background-color: {COLOR_PANEL_ALT};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_ACCENT_DARK};
    padding: 4px;
}}
"""


# Float sources are indexed straight off their IEEE754 bit pattern: the top
# 16 bits of a positive float32 (exponent plus 8 mantissa bits) are already a
# monotonic, logarithmic index. That gives 256 steps per stop across the whole
# float range for the cost of one shift, instead of a log2 pass per frame.
FLOAT_LUT_SIZE = 65536


FLOAT_INDEX_SHIFT = 16


EPSILON = 1e-8

"""Axral Cut Studio's shared dark visual system.

The stylesheet is intentionally centralized so the main window, docks, editors,
dialogs, and standalone preview all use the same visual language.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


THEME_COLORS = {
    "window": "#0b1220",
    "surface": "#111b2b",
    "surface_raised": "#172438",
    "surface_hover": "#20334b",
    "border": "#293b52",
    "border_subtle": "#1e2d41",
    "text": "#e8eef7",
    "text_muted": "#a5b4c7",
    "text_subtle": "#71839a",
    "accent": "#75c7ff",
    "accent_hover": "#9bd8ff",
    "accent_pressed": "#4ca9e8",
    "accent_soft": "#1b3852",
    "teal": "#79dbc6",
    "danger": "#ef8b91",
    "preview": "#070d16",
}

AXRAL_STYLESHEET = r"""
* {
    color: #e8eef7;
    font-family: "Inter", "Noto Sans CJK JP", "Yu Gothic UI", "Meiryo", sans-serif;
    font-size: 10pt;
    outline: none;
}
QMainWindow, QDialog {
    background: #0b1220;
}
QWidget {
    selection-background-color: #285477;
    selection-color: #f5fbff;
}
QMenuBar {
    background: #0e1726;
    border-bottom: 1px solid #293b52;
    padding: 4px 8px;
    spacing: 4px;
}
QMenuBar::item {
    background: transparent;
    border-radius: 6px;
    padding: 6px 11px;
    margin: 1px;
}
QMenuBar::item:selected {
    background: #20334b;
}
QMenu {
    background: #172438;
    border: 1px solid #344b66;
    border-radius: 9px;
    padding: 6px;
}
QMenu::item {
    padding: 7px 28px 7px 12px;
    border-radius: 5px;
    margin: 1px 2px;
}
QMenu::item:selected {
    background: #29435e;
    color: #f5fbff;
}
QMenu::separator {
    height: 1px;
    background: #2c4058;
    margin: 5px 8px;
}
QDockWidget {
    background: #111b2b;
    border: 1px solid #293b52;
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}
QDockWidget::title {
    background: #172438;
    color: #dce8f5;
    border-bottom: 1px solid #293b52;
    padding: 9px 12px;
    text-align: left;
    font-weight: 600;
}
QDockWidget::close-button, QDockWidget::float-button {
    background: transparent;
    border: none;
    border-radius: 5px;
    padding: 3px;
}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {
    background: #2a405a;
}
QTabWidget::pane {
    background: #111b2b;
    border: 1px solid #293b52;
    border-radius: 0 0 8px 8px;
}
QTabBar::tab {
    background: #121e2e;
    color: #9eafc3;
    border: 1px solid #293b52;
    border-bottom: none;
    padding: 8px 15px;
    margin-right: 3px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
}
QTabBar::tab:selected {
    background: #20334b;
    color: #eff8ff;
    border-color: #3b6388;
}
QTabBar::tab:hover:!selected {
    background: #1a2a3e;
}
QPushButton {
    background: #1b2a3d;
    color: #e7f0fa;
    border: 1px solid #344b66;
    border-radius: 8px;
    padding: 7px 13px;
    min-height: 20px;
}
QPushButton:hover {
    background: #263c55;
    border-color: #52799e;
}
QPushButton:pressed {
    background: #142235;
    border-color: #75c7ff;
}
QPushButton:disabled {
    background: #141e2c;
    color: #61738a;
    border-color: #253449;
}
QPushButton[primary="true"] {
    background: #25618a;
    color: #f6fbff;
    border-color: #3b8dbd;
    font-weight: 600;
}
QPushButton[primary="true"]:hover {
    background: #2d79a9;
    border-color: #75c7ff;
}
QPushButton[primary="true"]:pressed {
    background: #1d4d70;
}
QPushButton[variant="danger"] {
    background: #35232c;
    color: #ffc5ca;
    border-color: #70404b;
}
QPushButton[variant="danger"]:hover {
    background: #4a2b35;
    border-color: #b56b78;
}
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #0d1726;
    color: #e8eef7;
    border: 1px solid #30445d;
    border-radius: 7px;
    padding: 7px 9px;
    selection-background-color: #285477;
    min-height: 20px;
}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover,
QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border-color: #4b6d8d;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #75c7ff;
    background: #101d2e;
}
QComboBox::drop-down {
    border: none;
    width: 26px;
}
QComboBox QAbstractItemView {
    background: #172438;
    color: #e8eef7;
    border: 1px solid #344b66;
    selection-background-color: #285477;
    padding: 4px;
}
QCheckBox {
    spacing: 8px;
    color: #c6d3e2;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #506780;
    border-radius: 5px;
    background: #0d1726;
}
QCheckBox::indicator:hover {
    border-color: #75c7ff;
}
QCheckBox::indicator:checked {
    background: #3987b7;
    border-color: #75c7ff;
}
QLabel#secondaryLabel {
    color: #9aabc0;
}
QLabel#mutedLabel {
    color: #71839a;
}
QListWidget, QTreeWidget, QTableWidget {
    background: #0e1827;
    alternate-background-color: #121f30;
    color: #e1eaf4;
    border: 1px solid #283b52;
    border-radius: 8px;
    padding: 5px;
    outline: none;
}
QListWidget::item, QTreeWidget::item, QTableWidget::item {
    padding: 5px;
    border-radius: 5px;
}
QListWidget::item:selected, QTreeWidget::item:selected,
QTableWidget::item:selected {
    background: #254866;
    color: #f4faff;
}
QHeaderView::section {
    background: #1a2a3e;
    color: #c4d2e2;
    border: none;
    border-right: 1px solid #2d425b;
    border-bottom: 1px solid #2d425b;
    padding: 7px 9px;
    font-weight: 600;
}
QScrollArea, QAbstractScrollArea {
    background: #101a29;
    border: 1px solid #26394f;
    border-radius: 8px;
}
QScrollBar:vertical {
    background: #0e1827;
    width: 10px;
    margin: 3px;
    border-radius: 5px;
}
QScrollBar:horizontal {
    background: #0e1827;
    height: 10px;
    margin: 3px;
    border-radius: 5px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #3b526d;
    min-width: 28px;
    min-height: 28px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: #5d7896;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
    border: none;
}
QSplitter::handle {
    background: #1b2a3d;
}
QSplitter::handle:hover {
    background: #4b789b;
}
QStatusBar {
    background: #0e1726;
    color: #9cafc4;
    border-top: 1px solid #293b52;
}
QToolBar {
    background: #111b2b;
    border: none;
    border-bottom: 1px solid #293b52;
    spacing: 7px;
    padding: 6px 10px;
}
QToolBar::separator {
    background: #344b66;
    width: 1px;
    margin: 4px 7px;
}
QToolBar QToolButton {
    background: #1b2a3d;
    color: #e7f0fa;
    border: 1px solid #344b66;
    border-radius: 7px;
    padding: 6px 11px;
    margin: 1px;
}
QToolBar QToolButton:hover {
    background: #263c55;
    border-color: #52799e;
}
QToolBar QToolButton:pressed {
    background: #142235;
    border-color: #75c7ff;
}
QToolBar QToolButton[primary="true"] {
    background: #25618a;
    color: #f6fbff;
    border-color: #3b8dbd;
    font-weight: 600;
}
QToolBar QToolButton[primary="true"]:hover {
    background: #2d79a9;
    border-color: #75c7ff;
}
QWidget#scriptChatPanel {
    background: #111b2b;
    border: 1px solid #293b52;
    border-radius: 9px;
}
QWidget#projectBrowserPanel, QWidget#clipInspectorPanel {
    background: #111b2b;
}
QListWidget#projectAssetList {
    background: #0d1726;
    border: 1px solid #293b52;
    border-radius: 8px;
    padding: 5px;
}
QLabel#inspectorTitle {
    color: #eff7ff;
    font-size: 12pt;
    font-weight: 650;
    padding: 2px 1px;
}
QWidget#scriptTimelineCanvas {
    background: #0d1726;
}

QToolTip {
    background: #1b2a3d;
    color: #f1f7fd;
    border: 1px solid #56718d;
    border-radius: 6px;
    padding: 5px 8px;
}
QProgressBar {
    background: #0d1726;
    color: #e8eef7;
    border: 1px solid #30445d;
    border-radius: 6px;
    min-height: 10px;
    text-align: center;
}
QProgressBar::chunk {
    background: #3987b7;
    border-radius: 5px;
}
QGroupBox {
    background: #121e2e;
    border: 1px solid #293b52;
    border-radius: 9px;
    margin-top: 12px;
    padding: 12px 8px 8px 8px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: #b9cde0;
    font-weight: 600;
}
QFrame#panelSurface {
    background: #111b2b;
    border: 1px solid #293b52;
    border-radius: 10px;
}
QLabel#videoPreviewSurface {
    background: #070d16;
    color: #8495aa;
    border: 1px solid #293b52;
    border-radius: 12px;
}
QListWidget#transcriptList {
    background: #0d1726;
    border: 1px solid #293b52;
    border-radius: 9px;
    padding: 8px;
}
QLabel#transcriptBubble {
    background: #18263a;
    color: #e8eef7;
    border: 1px solid #2c4058;
    border-radius: 9px;
    padding: 9px 12px;
}
QScrollArea#timelineScrollArea {
    background: #0d1726;
    border: 1px solid #293b52;
    border-radius: 8px;
}
QLabel#timelineMeta {
    color: #a5b4c7;
    padding: 2px 5px;
}
QMainWindow::separator {
    background: #1e2d41;
    width: 5px;
    height: 5px;
}
"""


def apply_axral_theme(app: QApplication | None) -> None:
    """Apply the Axral dark theme once the QApplication exists."""
    if app is None:
        return
    if app.property("axralTheme") == "dark":
        return

    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(THEME_COLORS["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(THEME_COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor("#0d1726"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#121f30"))
    palette.setColor(QPalette.ColorRole.Text, QColor(THEME_COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(THEME_COLORS["surface_raised"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(THEME_COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#285477"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#f5fbff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(THEME_COLORS["surface_raised"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(THEME_COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Mid, QColor(THEME_COLORS["border"]))
    palette.setColor(QPalette.ColorRole.Dark, QColor(THEME_COLORS["window"]))
    palette.setColor(QPalette.ColorRole.Light, QColor(THEME_COLORS["surface_hover"]))
    app.setPalette(palette)

    font = QFont("Sans Serif")
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(AXRAL_STYLESHEET)
    app.setProperty("axralTheme", "dark")

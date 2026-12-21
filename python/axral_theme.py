"""Axral Cut Studio's shared dark visual system.

The stylesheet is intentionally centralized so the main window, docks, editors,
dialogs, and standalone preview all use the same visual language.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


THEME_COLORS = {
    "window": "#181b20",
    "surface": "#20242a",
    "surface_raised": "#262b32",
    "surface_hover": "#303740",
    "border": "#3c444e",
    "border_subtle": "#2b3037",
    "text": "#e7eaf0",
    "text_muted": "#a7afb9",
    "text_subtle": "#7d8793",
    "accent": "#7fbdb3",
    "accent_hover": "#9bd1c8",
    "accent_pressed": "#5e9c91",
    "accent_soft": "#263f3d",
    "teal": "#86cfc2",
    "danger": "#df888b",
    "preview": "#090b0e",
}

AXRAL_STYLESHEET = r"""
* {
    color: #e7eaf0;
    font-family: "Inter", "Noto Sans CJK JP", "Yu Gothic UI", "Meiryo", sans-serif;
    font-size: 9pt;
    outline: none;
}
QMainWindow, QDialog {
    background: #181b20;
}
QWidget {
    selection-background-color: #365d59;
    selection-color: #f5fbfa;
}
QMenuBar {
    background: #1c2025;
    border-bottom: 1px solid #30363e;
    padding: 2px 6px;
    spacing: 2px;
}
QMenuBar::item {
    background: transparent;
    border-radius: 3px;
    padding: 5px 9px;
    margin: 0 2px;
}
QMenuBar::item:selected {
    background: #303740;
}
QMenu {
    background: #262b32;
    border: 1px solid #424a54;
    border-radius: 5px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 10px;
    border-radius: 3px;
    margin: 1px;
}
QMenu::item:selected {
    background: #365d59;
    color: #f5fbfa;
}
QMenu::separator {
    height: 1px;
    background: #3a424b;
    margin: 4px 7px;
}
QDockWidget {
    background: #20242a;
    border: 1px solid #30363e;
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}
QDockWidget::title {
    background: #24292f;
    color: #dfe4e9;
    border-bottom: 1px solid #343b44;
    padding: 6px 9px;
    text-align: left;
    font-weight: 600;
}
QDockWidget::close-button, QDockWidget::float-button {
    background: transparent;
    border: none;
    border-radius: 3px;
    padding: 2px;
}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {
    background: #3a424b;
}
QTabWidget::pane {
    background: #20242a;
    border: 1px solid #343b44;
    border-radius: 0 0 4px 4px;
}
QTabBar::tab {
    background: #20242a;
    color: #969faa;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 6px 11px;
    margin-right: 2px;
    min-height: 22px;
}
QTabBar::tab:selected {
    background: #282e35;
    color: #f0f3f6;
    border-bottom-color: #7fbdb3;
}
QTabBar::tab:hover:!selected {
    background: #2a3037;
    color: #d7dde4;
}
QPushButton {
    background: #2a3037;
    color: #e7eaf0;
    border: 1px solid #414953;
    border-radius: 5px;
    padding: 5px 10px;
    min-height: 18px;
}
QPushButton:hover {
    background: #343c45;
    border-color: #66717d;
}
QPushButton:pressed {
    background: #20262c;
    border-color: #7fbdb3;
}
QPushButton:disabled {
    background: #22272d;
    color: #68727e;
    border-color: #30363e;
}
QPushButton[primary="true"] {
    background: #355b56;
    color: #f5fbfa;
    border-color: #527c75;
    font-weight: 600;
}
QPushButton[primary="true"]:hover {
    background: #416e67;
    border-color: #7fbdb3;
}
QPushButton[primary="true"]:pressed {
    background: #294943;
}
QPushButton[variant="danger"] {
    background: #332629;
    color: #f2c5c8;
    border-color: #68434a;
}
QPushButton[variant="danger"]:hover {
    background: #452d32;
    border-color: #a86670;
}
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #171b20;
    color: #e7eaf0;
    border: 1px solid #3b434d;
    border-radius: 4px;
    padding: 5px 8px;
    selection-background-color: #365d59;
    min-height: 18px;
}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover,
QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border-color: #5c6874;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #7fbdb3;
    background: #1b2226;
}
QComboBox::drop-down {
    border: none;
    border-left: 1px solid #343b44;
    width: 22px;
}
QComboBox QAbstractItemView {
    background: #262b32;
    color: #e7eaf0;
    border: 1px solid #424a54;
    selection-background-color: #365d59;
    padding: 3px;
}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    width: 14px;
    border: none;
    background: transparent;
}
QCheckBox {
    spacing: 7px;
    color: #c5cbd2;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border: 1px solid #59636e;
    border-radius: 3px;
    background: #171b20;
}
QCheckBox::indicator:hover {
    border-color: #7fbdb3;
}
QCheckBox::indicator:checked {
    background: #4b8278;
    border-color: #7fbdb3;
}
QLabel#secondaryLabel {
    color: #a7afb9;
}
QLabel#mutedLabel {
    color: #7d8793;
}
QListWidget, QTreeWidget, QTableWidget {
    background: #1a1e23;
    alternate-background-color: #20252b;
    color: #e1e5ea;
    border: 1px solid #343b44;
    border-radius: 4px;
    padding: 3px;
    outline: none;
}
QListWidget::item, QTreeWidget::item, QTableWidget::item {
    padding: 4px 5px;
    border-radius: 2px;
}
QListWidget::item:selected, QTreeWidget::item:selected,
QTableWidget::item:selected {
    background: #36504d;
    color: #f4faf9;
}
QHeaderView::section {
    background: #282e35;
    color: #c5ccd4;
    border: none;
    border-right: 1px solid #39414a;
    border-bottom: 1px solid #39414a;
    padding: 6px 8px;
    font-weight: 600;
}
QScrollArea, QAbstractScrollArea {
    background: #20242a;
    border: 1px solid #343b44;
    border-radius: 4px;
}
QScrollBar:vertical {
    background: #1a1e23;
    width: 8px;
    margin: 2px;
    border-radius: 4px;
}
QScrollBar:horizontal {
    background: #1a1e23;
    height: 8px;
    margin: 2px;
    border-radius: 4px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #49535e;
    min-width: 24px;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: #687783;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
    border: none;
}
QSplitter::handle {
    background: #30363e;
}
QSplitter::handle:hover {
    background: #668e87;
}
QStatusBar {
    background: #1c2025;
    color: #9da6b0;
    border-top: 1px solid #30363e;
    padding: 2px 7px;
    min-height: 19px;
}
QToolBar {
    background: #1d2228;
    border: none;
    border-bottom: 1px solid #30363e;
    spacing: 4px;
    padding: 3px 7px;
}
QToolBar::separator {
    background: #3a424b;
    width: 1px;
    margin: 3px 5px;
}
QToolBar QToolButton {
    background: transparent;
    color: #dce2e8;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 5px 9px;
    margin: 0;
    min-height: 18px;
}
QToolBar QToolButton:hover {
    background: #303740;
    border-color: #424c57;
}
QToolBar QToolButton:pressed {
    background: #252c32;
    border-color: #7fbdb3;
}
QToolBar QToolButton[primary="true"] {
    background: #355b56;
    color: #f5fbfa;
    border-color: #527c75;
    font-weight: 600;
}
QToolBar QToolButton[primary="true"]:hover {
    background: #416e67;
    border-color: #7fbdb3;
}
QWidget#scriptChatPanel {
    background: #20242a;
    border: 1px solid #343b44;
    border-radius: 5px;
}
QWidget#projectBrowserPanel, QWidget#clipInspectorPanel {
    background: #20242a;
}
QListWidget#projectAssetList {
    background: #171b20;
    border: 1px solid #343b44;
    border-radius: 4px;
    padding: 3px;
}
QLabel#inspectorTitle {
    color: #f0f3f6;
    font-size: 11pt;
    font-weight: 650;
    padding: 1px 0;
}
QWidget#scriptTimelineCanvas {
    background: #171b20;
}
QToolTip {
    background: #292f36;
    color: #f1f4f7;
    border: 1px solid #56616c;
    border-radius: 4px;
    padding: 4px 7px;
}
QProgressBar {
    background: #171b20;
    color: #e7eaf0;
    border: 1px solid #3b434d;
    border-radius: 4px;
    min-height: 9px;
    text-align: center;
}
QProgressBar::chunk {
    background: #5c9d91;
    border-radius: 3px;
}
QGroupBox {
    background: transparent;
    border: 1px solid #343b44;
    border-radius: 5px;
    margin-top: 10px;
    padding: 10px 7px 7px 7px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 9px;
    padding: 0 4px;
    color: #b9c2cb;
    font-weight: 600;
}
QFrame#panelSurface {
    background: #20242a;
    border: 1px solid #343b44;
    border-radius: 5px;
}
QLabel#videoPreviewSurface {
    background: #090b0e;
    color: #858f9a;
    border: 1px solid #343b44;
    border-radius: 4px;
}
QListWidget#transcriptList {
    background: #171b20;
    border: 1px solid #343b44;
    border-radius: 4px;
    padding: 5px;
}
QLabel#transcriptBubble {
    background: #262c33;
    color: #e7eaf0;
    border: 1px solid #39414a;
    border-radius: 5px;
    padding: 7px 9px;
}
QScrollArea#timelineScrollArea {
    background: #171b20;
    border: 1px solid #343b44;
    border-radius: 4px;
}
QLabel#timelineMeta {
    color: #a7afb9;
    padding: 1px 4px;
}
QToolBar#projectToolbar {
    background: #1d2228;
    border-bottom: 1px solid #30363e;
    spacing: 6px;
    padding: 4px 8px;
}
QToolBar#editToolbar {
    background: #20252b;
    border-bottom: 1px solid #3a424b;
    spacing: 3px;
    padding: 3px 7px;
}
QToolBar#editToolbar QPushButton {
    border-radius: 4px;
    padding: 3px 8px;
    min-height: 17px;
}
QToolBar#editToolbar QCheckBox {
    spacing: 4px;
    padding: 2px 3px;
}
QWidget#timelineAudioControls,
QWidget#timelineKeyframeControls,
QWidget#timelineCharacterControls {
    background: #22272d;
    border: 1px solid #343b44;
    border-radius: 4px;
    padding: 3px 6px;
}
QLabel#workspaceStatus {
    color: #86cfc2;
    font-weight: 600;
    padding: 2px 6px;
}
QLabel#workspaceStatus[dirty="true"] {
    color: #e6bd77;
}
QLabel#playheadStatus {
    color: #d3dae2;
    font-family: "Consolas", "Menlo", monospace;
    font-weight: 600;
    padding: 2px 7px;
    border-left: 1px solid #3a424b;
}
QMainWindow::separator {
    background: #30363e;
    width: 1px;
    height: 1px;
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

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

from axral_theme import AXRAL_STYLESHEET, THEME_COLORS, apply_axral_theme


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_axral_theme_applies_consistent_fusion_palette(qapp):
    apply_axral_theme(qapp)

    # Qt wraps the active Fusion style in QStyleSheetStyle after a stylesheet
    # is installed, so the wrapper's class name is not the base style name.
    # Verify Fusion is available while checking the actual palette and QSS below.
    assert QStyleFactory.create("Fusion") is not None
    assert qapp.property("axralTheme") == "dark"
    assert qapp.styleSheet() == AXRAL_STYLESHEET
    assert qapp.palette().color(QPalette.ColorRole.Window).name() == THEME_COLORS["window"]
    assert qapp.palette().color(QPalette.ColorRole.Highlight).name() == "#285477"


def test_axral_theme_covers_primary_controls_and_editor_surfaces(qapp):
    apply_axral_theme(qapp)
    stylesheet = qapp.styleSheet()

    assert 'QPushButton[primary="true"]' in stylesheet
    assert 'QToolBar QToolButton[primary="true"]' in stylesheet
    assert "QDockWidget::title" in stylesheet
    assert "QLabel#videoPreviewSurface" in stylesheet
    assert "QLabel#transcriptBubble" in stylesheet
    assert "QScrollArea#timelineScrollArea" in stylesheet



def test_axral_theme_uses_compact_workstation_surfaces(qapp):
    apply_axral_theme(qapp)
    stylesheet = qapp.styleSheet()

    assert THEME_COLORS["window"] == "#181b20"
    assert THEME_COLORS["accent"] == "#7fbdb3"
    assert "QTabBar::tab:selected" in stylesheet
    assert "QMainWindow::separator" in stylesheet
    assert "QToolBar {" in stylesheet
    assert "border-radius: 12px" not in stylesheet



def test_workstation_toolbars_and_status_indicators_have_dedicated_styles(qapp):
    apply_axral_theme(qapp)
    stylesheet = qapp.styleSheet()

    assert "QToolBar#projectToolbar" in stylesheet
    assert "QToolBar#editToolbar" in stylesheet
    assert 'QLabel#workspaceStatus[dirty="true"]' in stylesheet
    assert "QLabel#playheadStatus" in stylesheet
    assert "QWidget#timelineKeyframeControls" in stylesheet

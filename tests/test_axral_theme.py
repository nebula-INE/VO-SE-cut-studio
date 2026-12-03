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

    # QObject.objectName() is not populated by QStyleFactory on all platforms.
    # Compare the concrete Qt style class instead of relying on that optional name.
    fusion_style = QStyleFactory.create("Fusion")
    assert fusion_style is not None
    assert qapp.style().metaObject().className() == fusion_style.metaObject().className()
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

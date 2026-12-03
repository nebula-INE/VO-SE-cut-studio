from __future__ import annotations

from PySide6.QtGui import QPalette

from axral_theme import AXRAL_STYLESHEET, THEME_COLORS, apply_axral_theme


def test_axral_theme_applies_consistent_fusion_palette(qapp):
    apply_axral_theme(qapp)

    assert qapp.style().objectName().lower() == "fusion"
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

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow, QToolBar, QWidget

from workspace_focus import ViewerFocusController


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    app.processEvents()


def test_viewer_focus_mode_restores_each_panels_previous_visibility(qapp):
    window = QMainWindow()
    window.menuBar().addMenu("ファイル")
    window.statusBar().addPermanentWidget(QLabel("Ready"))
    window.setCentralWidget(QWidget(window))

    visible_dock = QDockWidget("Visible", window)
    visible_dock.setWidget(QWidget())
    hidden_dock = QDockWidget("Hidden", window)
    hidden_dock.setWidget(QWidget())
    window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, visible_dock)
    window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, hidden_dock)
    hidden_dock.hide()

    visible_toolbar = QToolBar("Visible toolbar", window)
    hidden_toolbar = QToolBar("Hidden toolbar", window)
    window.addToolBar(visible_toolbar)
    window.addToolBar(hidden_toolbar)
    hidden_toolbar.hide()

    window.resize(1000, 700)
    window.show()
    qapp.processEvents()

    controller = ViewerFocusController(window)
    assert not visible_dock.isHidden()
    assert hidden_dock.isHidden()
    assert not visible_toolbar.isHidden()
    assert hidden_toolbar.isHidden()
    assert not window.menuBar().isHidden()
    assert not window.statusBar().isHidden()

    controller.set_enabled(True)
    qapp.processEvents()
    assert controller.enabled
    assert visible_dock.isHidden()
    assert hidden_dock.isHidden()
    assert visible_toolbar.isHidden()
    assert hidden_toolbar.isHidden()
    assert window.menuBar().isHidden()
    assert window.statusBar().isHidden()

    # Re-entering focus mode must not overwrite the first visibility snapshot.
    controller.set_enabled(True)
    controller.set_enabled(False)
    qapp.processEvents()

    assert not controller.enabled
    assert not visible_dock.isHidden()
    assert hidden_dock.isHidden()
    assert not visible_toolbar.isHidden()
    assert hidden_toolbar.isHidden()
    assert not window.menuBar().isHidden()
    assert not window.statusBar().isHidden()
    window.close()

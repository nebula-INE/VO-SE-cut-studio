from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QMainWindow, QWidget

from workspace_layout import (
    clear_workspace_layout,
    restore_workspace_layout,
    save_workspace_layout,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _window_with_dock(area: Qt.DockWidgetArea) -> tuple[QMainWindow, QDockWidget]:
    window = QMainWindow()
    window.setObjectName("workspaceTestWindow")
    window.setCentralWidget(QWidget(window))
    dock = QDockWidget("Test panel", window)
    dock.setObjectName("workspaceTestDock")
    window.addDockWidget(area, dock)
    return window, dock


def _settings(tmp_path) -> QSettings:
    return QSettings(
        str(tmp_path / "workspace.ini"),
        QSettings.Format.IniFormat,
    )


def test_restore_workspace_returns_false_without_saved_layout(qapp, tmp_path):
    settings = _settings(tmp_path)
    window, _dock = _window_with_dock(Qt.DockWidgetArea.RightDockWidgetArea)

    assert restore_workspace_layout(window, settings) is False

    window.close()


def test_workspace_round_trip_restores_dock_placement(qapp, tmp_path):
    settings = _settings(tmp_path)
    source, _source_dock = _window_with_dock(Qt.DockWidgetArea.LeftDockWidgetArea)
    source.resize(1200, 800)
    source.show()
    qapp.processEvents()

    assert save_workspace_layout(source, settings) is True
    assert settings.contains("workspace/geometry")
    assert settings.contains("workspace/state")

    restored, restored_dock = _window_with_dock(Qt.DockWidgetArea.RightDockWidgetArea)
    restored.show()
    qapp.processEvents()

    assert restore_workspace_layout(restored, settings) is True
    assert restored.dockWidgetArea(restored_dock) == Qt.DockWidgetArea.LeftDockWidgetArea

    source.close()
    restored.close()


def test_clear_workspace_removes_saved_geometry_and_state(qapp, tmp_path):
    settings = _settings(tmp_path)
    window, _dock = _window_with_dock(Qt.DockWidgetArea.RightDockWidgetArea)

    assert save_workspace_layout(window, settings) is True
    clear_workspace_layout(settings)

    assert not settings.contains("workspace/geometry")
    assert not settings.contains("workspace/state")
    assert restore_workspace_layout(window, settings) is False

    window.close()

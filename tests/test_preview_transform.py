from __future__ import annotations

import os
import sys
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.modules.setdefault("aural_engine", types.SimpleNamespace(VideoDecoder=object))

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from preview import VideoPreviewWidget


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    app.processEvents()


def _editable_preview(qapp):
    widget = VideoPreviewWidget()
    widget.resize(640, 480)
    widget.show()
    widget.show_frame(np.zeros((480, 640, 3), dtype=np.uint8))
    widget.set_visual_transform({
        "clip_id": "clip-1",
        "kind": "video",
        "position_x": 0.5,
        "position_y": 0.5,
        "scale": 0.5,
        "rotation_deg": 0.0,
        "editable": True,
    })
    qapp.processEvents()
    return widget


def test_preview_drag_moves_selected_clip_and_emits_one_edit_completion(qapp):
    widget = _editable_preview(qapp)
    events = []
    widget.visual_transform_changed.connect(
        lambda changes, finished: events.append((changes, finished))
    )

    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(320, 240))
    QTest.mouseMove(widget, QPoint(340, 260), 10)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(340, 260))
    qapp.processEvents()

    assert events
    assert events[0][0]["position_x"] == pytest.approx(0.5625)
    assert events[0][0]["position_y"] == pytest.approx(0.5833333)
    assert events[-1] == ({}, True)
    widget.close()


def test_preview_corner_handle_scales_selected_clip(qapp):
    widget = _editable_preview(qapp)
    events = []
    widget.visual_transform_changed.connect(
        lambda changes, finished: events.append((changes, finished))
    )

    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(480, 360))
    QTest.mouseMove(widget, QPoint(520, 390), 10)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(520, 390))
    qapp.processEvents()

    scale_events = [changes["scale"] for changes, _finished in events if "scale" in changes]
    assert scale_events
    assert scale_events[-1] == pytest.approx(0.625)
    widget.close()


def test_preview_rotation_handle_rotates_selected_clip(qapp):
    widget = _editable_preview(qapp)
    events = []
    widget.visual_transform_changed.connect(
        lambda changes, finished: events.append((changes, finished))
    )

    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(320, 92))
    QTest.mouseMove(widget, QPoint(468, 240), 10)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(468, 240))
    qapp.processEvents()

    rotations = [
        changes["rotation_deg"]
        for changes, _finished in events if "rotation_deg" in changes
    ]
    assert rotations
    assert rotations[-1] == pytest.approx(90.0)
    widget.close()

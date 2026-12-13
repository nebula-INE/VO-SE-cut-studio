from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import Qt

from project_browser import ProjectBrowserWidget
from project_model import ProjectAsset


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    app.processEvents()


def _asset(asset_id: str, name: str, kind: str) -> ProjectAsset:
    return ProjectAsset(
        id=asset_id,
        name=name,
        kind=kind,
        path=f"/assets/{name}",
        managed=False,
    )


def test_browser_lists_assets_and_reports_missing_files(qapp, tmp_path):
    browser = ProjectBrowserWidget()
    assets = [
        _asset("video-1", "scene.mp4", "video"),
        _asset("audio-1", "voice.wav", "audio"),
    ]
    existing = tmp_path / "scene.mp4"
    existing.touch()

    browser.set_assets(
        assets,
        path_resolver=lambda asset: existing if asset.id == "video-1" else tmp_path / "absent.wav",
    )

    assert browser.asset_list.count() == 2
    assert "scene.mp4" in browser.asset_list.item(0).text()
    assert "見つかりません" in browser.status_label.text()
    assert "scene.mp4" in browser.asset_list.item(0).toolTip()
    assert browser.asset_list.item(1).foreground().color().name() == "#ef8b91"

    browser.close()
    browser.deleteLater()


def test_browser_search_and_kind_filter_are_combined(qapp):
    browser = ProjectBrowserWidget()
    browser.set_assets([
        _asset("video-1", "scene.mp4", "video"),
        _asset("audio-1", "voice.wav", "audio"),
        _asset("video-2", "intro.mp4", "video"),
    ])

    def item_for(asset_id: str):
        return next(
            browser.asset_list.item(index)
            for index in range(browser.asset_list.count())
            if browser.asset_list.item(index).data(Qt.ItemDataRole.UserRole) == asset_id
        )

    scene_item = item_for("video-1")
    voice_item = item_for("audio-1")
    intro_item = item_for("video-2")

    browser.search_edit.setText("scene")
    assert not scene_item.isHidden()
    assert voice_item.isHidden()
    assert intro_item.isHidden()

    browser.search_edit.clear()
    browser.kind_filter.setCurrentIndex(browser.kind_filter.findData("audio"))
    assert not voice_item.isHidden()
    assert scene_item.isHidden()
    assert intro_item.isHidden()

    browser.close()
    browser.deleteLater()


def test_browser_activation_emits_selected_asset_id(qapp):
    browser = ProjectBrowserWidget()
    browser.set_assets([_asset("video-1", "scene.mp4", "video")])
    activated = []
    browser.asset_activated.connect(activated.append)

    browser.asset_list.setCurrentRow(0)
    assert browser.place_button.isEnabled()
    browser.activate_selected()

    assert activated == ["video-1"]

    browser.close()
    browser.deleteLater()


def test_browser_filter_clears_selection_when_selected_asset_is_hidden(qapp):
    browser = ProjectBrowserWidget()
    browser.set_assets([
        _asset("video-1", "scene.mp4", "video"),
        _asset("audio-1", "voice.wav", "audio"),
    ])
    browser.asset_list.setCurrentItem(
        next(
            browser.asset_list.item(index)
            for index in range(browser.asset_list.count())
            if browser.asset_list.item(index).data(Qt.ItemDataRole.UserRole) == "video-1"
        )
    )
    assert browser.place_button.isEnabled()

    browser.search_edit.setText("voice")

    assert browser.selected_asset_id() is None
    assert not browser.place_button.isEnabled()

    browser.close()
    browser.deleteLater()

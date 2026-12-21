"""Temporary focus mode for dock-based editing workspaces."""

from __future__ import annotations

from PySide6.QtWidgets import QDockWidget, QMainWindow, QToolBar


class ViewerFocusController:
    """Hide editor chrome temporarily and restore each panel's prior visibility."""

    def __init__(self, window: QMainWindow) -> None:
        self._window = window
        self._saved_visibility: dict | None = None

    @property
    def enabled(self) -> bool:
        return self._saved_visibility is not None

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled:
            if self._saved_visibility is not None:
                return
            menu_bar = self._window.menuBar()
            status_bar = self._window.statusBar()
            self._saved_visibility = {
                "docks": [
                    (widget, not widget.isHidden())
                    for widget in self._window.findChildren(QDockWidget)
                ],
                "toolbars": [
                    (widget, not widget.isHidden())
                    for widget in self._window.findChildren(QToolBar)
                ],
                "menu_bar": (menu_bar, not menu_bar.isHidden()),
                "status_bar": (status_bar, not status_bar.isHidden()),
            }
            for widget, _visible in self._saved_visibility["docks"]:
                widget.hide()
            for widget, _visible in self._saved_visibility["toolbars"]:
                widget.hide()
            menu_bar.hide()
            status_bar.hide()
            return

        if self._saved_visibility is None:
            return
        saved = self._saved_visibility
        self._saved_visibility = None
        for widget, visible in saved["docks"]:
            widget.setVisible(visible)
        for widget, visible in saved["toolbars"]:
            widget.setVisible(visible)
        menu_bar, menu_visible = saved["menu_bar"]
        status_bar, status_visible = saved["status_bar"]
        menu_bar.setVisible(menu_visible)
        status_bar.setVisible(status_visible)

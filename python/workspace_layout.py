"""Persistence helpers for Axral Cut Studio's dock-based workspace."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDockWidget, QMainWindow


_WORKSPACE_PRESETS = {
    "editing": {
        "visible_docks": frozenset({"project", "timeline", "inspector"}),
        "active_dock": "inspector",
    },
    "script": {
        "visible_docks": frozenset({"project", "timeline", "script"}),
        "active_dock": "script",
    },
}
_WORKSPACE_DOCK_NAMES = ("project", "timeline", "script", "inspector")


def apply_workspace_preset(
    docks: Mapping[str, QDockWidget],
    preset: str,
) -> None:
    """Show the panels for a named workflow without changing their dock positions.

    Unknown optional docks (for example the VRM preview) are left untouched.
    The selected right-side panel is raised so tabified docks switch immediately.
    """
    if preset not in _WORKSPACE_PRESETS:
        choices = ", ".join(sorted(_WORKSPACE_PRESETS))
        raise ValueError(f"Unknown workspace preset {preset!r}; choose from: {choices}")

    config = _WORKSPACE_PRESETS[preset]
    visible_docks = config["visible_docks"]
    for name in _WORKSPACE_DOCK_NAMES:
        dock = docks.get(name)
        if dock is not None:
            dock.setVisible(name in visible_docks)

    active_dock = docks.get(config["active_dock"])
    if active_dock is not None:
        active_dock.raise_()


_ORGANIZATION = "Axral"
_APPLICATION = "CutStudio"
_SETTINGS_PREFIX = "workspace"
_LAYOUT_VERSION = 3


def _default_settings() -> QSettings:
    return QSettings(_ORGANIZATION, _APPLICATION)


def save_workspace_layout(
    window: QMainWindow,
    settings: QSettings | None = None,
) -> bool:
    """Persist the main-window geometry and named dock arrangement."""
    target = settings if settings is not None else _default_settings()
    target.setValue(f"{_SETTINGS_PREFIX}/geometry", window.saveGeometry())
    target.setValue(
        f"{_SETTINGS_PREFIX}/state",
        window.saveState(_LAYOUT_VERSION),
    )
    target.sync()
    return target.status() == QSettings.Status.NoError


def restore_workspace_layout(
    window: QMainWindow,
    settings: QSettings | None = None,
) -> bool:
    """Restore a previously saved workspace when both settings are available."""
    target = settings if settings is not None else _default_settings()
    geometry = target.value(f"{_SETTINGS_PREFIX}/geometry")
    state = target.value(f"{_SETTINGS_PREFIX}/state")
    if not geometry or not state:
        return False
    if not window.restoreGeometry(geometry):
        return False
    return bool(window.restoreState(state, _LAYOUT_VERSION))


def clear_workspace_layout(settings: QSettings | None = None) -> None:
    """Remove persisted workspace data so the standard layout is used again."""
    target = settings if settings is not None else _default_settings()
    target.remove(_SETTINGS_PREFIX)
    target.sync()

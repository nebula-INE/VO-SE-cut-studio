"""Dockable project media browser for Axral Cut Studio."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from project_model import ProjectAsset


_KIND_LABELS = {
    "video": "動画",
    "audio": "音声",
    "image": "画像",
    "character": "キャラクター",
    "motion": "モーション",
    "other": "その他",
}
_KIND_ORDER = tuple(_KIND_LABELS)


class ProjectBrowserWidget(QWidget):
    """Searchable project-asset list designed to live in a QDockWidget."""

    add_assets_requested = Signal()
    asset_activated = Signal(str)
    asset_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("projectBrowserPanel")
        self._assets: list[ProjectAsset] = []
        self._assets_by_id: dict[str, ProjectAsset] = {}
        self._asset_status: dict[str, tuple[bool, str]] = {}
        self._missing_count = 0

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("素材名・ファイル名を検索...")
        self.kind_filter = QComboBox()
        self.kind_filter.addItem("すべての種類", "")
        for kind in _KIND_ORDER:
            self.kind_filter.addItem(_KIND_LABELS[kind], kind)

        self.asset_list = QListWidget()
        self.asset_list.setObjectName("projectAssetList")
        self.asset_list.setAlternatingRowColors(True)
        self.asset_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.asset_list.setMinimumWidth(190)

        self.status_label = QLabel("素材はまだありません")
        self.status_label.setObjectName("secondaryLabel")
        self.status_label.setWordWrap(True)

        self.add_button = QPushButton("＋ 素材を追加")
        self.add_button.setProperty("primary", True)
        self.place_button = QPushButton("タイムラインに配置")
        self.place_button.setEnabled(False)

        filters = QHBoxLayout()
        filters.addWidget(self.search_edit, stretch=1)
        filters.addWidget(self.kind_filter)

        actions = QHBoxLayout()
        actions.addWidget(self.add_button)
        actions.addWidget(self.place_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(8)
        layout.addLayout(filters)
        layout.addWidget(self.asset_list, stretch=1)
        layout.addWidget(self.status_label)
        layout.addLayout(actions)

        self.search_edit.textChanged.connect(self._apply_filter)
        self.kind_filter.currentIndexChanged.connect(self._apply_filter)
        self.asset_list.currentItemChanged.connect(self._on_current_item_changed)
        self.asset_list.itemDoubleClicked.connect(self._activate_item)
        self.add_button.clicked.connect(self.add_assets_requested.emit)
        self.place_button.clicked.connect(self.activate_selected)

    def set_assets(
        self,
        assets: Iterable[ProjectAsset],
        path_resolver: Callable[[ProjectAsset], str | Path] | None = None,
        *,
        selected_asset_id: str | None = None,
    ) -> None:
        """Refresh the visible asset list without changing project ownership."""
        self._assets = sorted(
            list(assets),
            key=lambda asset: (
                _KIND_ORDER.index(asset.kind) if asset.kind in _KIND_ORDER else len(_KIND_ORDER),
                asset.name.casefold(),
            ),
        )
        self._assets_by_id = {asset.id: asset for asset in self._assets}
        self._asset_status.clear()
        self.asset_list.clear()

        missing_count = 0
        for asset in self._assets:
            try:
                resolved = Path(path_resolver(asset)) if path_resolver else Path(asset.path)
                exists = resolved.exists()
                resolved_text = str(resolved)
            except (OSError, RuntimeError, ValueError) as exc:
                exists = False
                resolved_text = f"{asset.path} ({exc})"

            if not exists:
                missing_count += 1
            self._asset_status[asset.id] = (exists, resolved_text)

            kind_label = _KIND_LABELS.get(asset.kind, asset.kind)
            state_label = "利用可能" if exists else "見つかりません"
            storage_label = "プロジェクト内" if asset.managed else "外部参照"
            item = QListWidgetItem(f"{kind_label}   {asset.name}")
            item.setData(Qt.ItemDataRole.UserRole, asset.id)
            item.setToolTip(
                f"{asset.name}\n種類: {kind_label}\n状態: {state_label}"
                f"\n保存方法: {storage_label}\n場所: {resolved_text}"
            )
            if not exists:
                item.setForeground(QColor("#ef8b91"))
            self.asset_list.addItem(item)

        self._missing_count = missing_count
        total = len(self._assets)
        if total == 0:
            self.status_label.setText("素材はまだありません。上のボタンから追加できます。")
        else:
            self.status_label.setText(
                f"{total} 件の素材"
                + (f" · {missing_count} 件が見つかりません" if missing_count else "")
            )

        self._apply_filter()
        if selected_asset_id:
            self.select_asset(selected_asset_id)

    def select_asset(self, asset_id: str) -> bool:
        for index in range(self.asset_list.count()):
            item = self.asset_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                self.asset_list.setCurrentItem(item)
                return True
        return False

    def selected_asset_id(self) -> str | None:
        item = self.asset_list.currentItem()
        if item is None:
            return None
        value = item.data(Qt.ItemDataRole.UserRole)
        return value if isinstance(value, str) else None

    def activate_selected(self) -> None:
        asset_id = self.selected_asset_id()
        if asset_id:
            self.asset_activated.emit(asset_id)

    def _activate_item(self, item: QListWidgetItem) -> None:
        asset_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(asset_id, str):
            self.asset_activated.emit(asset_id)

    def _on_current_item_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        asset_id = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.place_button.setEnabled(isinstance(asset_id, str))
        if isinstance(asset_id, str):
            self.asset_selected.emit(asset_id)

    def _apply_filter(self, *_args) -> None:
        query = self.search_edit.text().strip().casefold()
        selected_kind = self.kind_filter.currentData()
        visible = 0

        for index in range(self.asset_list.count()):
            item = self.asset_list.item(index)
            asset_id = item.data(Qt.ItemDataRole.UserRole)
            asset = self._assets_by_id.get(asset_id)
            if asset is None:
                item.setHidden(True)
                continue
            matches_query = (
                not query
                or query in asset.name.casefold()
                or query in asset.path.casefold()
            )
            matches_kind = not selected_kind or asset.kind == selected_kind
            item.setHidden(not (matches_query and matches_kind))
            if not item.isHidden():
                visible += 1

        current = self.asset_list.currentItem()
        if current is not None and current.isHidden():
            self.asset_list.setCurrentRow(-1)

        if self._assets and visible == 0:
            self.status_label.setText("条件に一致する素材はありません")
        elif self._assets:
            summary = (
                f"{visible} / {len(self._assets)} 件を表示"
                if query or selected_kind
                else f"{len(self._assets)} 件の素材"
            )
            if self._missing_count:
                summary += f" · {self._missing_count} 件が見つかりません"
            self.status_label.setText(summary)

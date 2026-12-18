"""Context-sensitive clip property inspector for Axral Cut Studio."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from project_model import ProjectAsset
from timeline_model import TimelineClip, TimelineTrack


_KIND_LABELS = {
    "video": "動画",
    "audio": "音声",
    "image": "画像",
    "voice": "音声合成",
    "text": "テキスト",
    "character": "キャラクター",
    "motion": "モーション",
    "other": "その他",
}


def _spinbox(
    minimum: float,
    maximum: float,
    *,
    decimals: int = 2,
    step: float = 0.1,
    suffix: str = "",
) -> QDoubleSpinBox:
    control = QDoubleSpinBox()
    control.setRange(minimum, maximum)
    control.setDecimals(decimals)
    control.setSingleStep(step)
    control.setKeyboardTracking(False)
    if suffix:
        control.setSuffix(suffix)
    return control


class ClipInspectorWidget(QWidget):
    """Show the selected clip's source and edit its common properties."""

    edit_requested = Signal(str, dict)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("clipInspectorPanel")
        self._clip_id: str | None = None

        self.title_label = QLabel("クリップ未選択")
        self.title_label.setObjectName("inspectorTitle")
        self.title_label.setWordWrap(True)
        self.summary_label = QLabel("タイムライン上のクリップを選択すると詳細を表示します。")
        self.summary_label.setObjectName("secondaryLabel")
        self.summary_label.setWordWrap(True)
        self.asset_path_label = QLabel("")
        self.asset_path_label.setObjectName("mutedLabel")
        self.asset_path_label.setWordWrap(True)
        self.asset_path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )

        self.timing_group = QGroupBox("配置・トリミング")
        timing_form = QFormLayout(self.timing_group)
        self.start_spinbox = _spinbox(0.0, 36000.0, suffix=" s")
        self.duration_spinbox = _spinbox(0.05, 36000.0, suffix=" s")
        self.source_in_spinbox = _spinbox(0.0, 36000.0, suffix=" s")
        timing_form.addRow("開始位置", self.start_spinbox)
        timing_form.addRow("長さ", self.duration_spinbox)
        timing_form.addRow("素材の開始位置", self.source_in_spinbox)
        self.apply_timing_button = QPushButton("配置・トリミングを適用")
        timing_form.addRow(self.apply_timing_button)

        self.audio_group = QGroupBox("音声")
        audio_form = QFormLayout(self.audio_group)
        self.volume_spinbox = _spinbox(0.0, 100.0, decimals=0, step=5.0, suffix="%")
        self.fade_in_spinbox = _spinbox(0.0, 600.0, suffix=" s")
        self.fade_out_spinbox = _spinbox(0.0, 600.0, suffix=" s")
        audio_form.addRow("音量", self.volume_spinbox)
        audio_form.addRow("フェードイン", self.fade_in_spinbox)
        audio_form.addRow("フェードアウト", self.fade_out_spinbox)
        self.apply_audio_button = QPushButton("音声設定を適用")
        audio_form.addRow(self.apply_audio_button)

        self.character_group = QGroupBox("映像・キャラクター変形")
        character_form = QFormLayout(self.character_group)
        self.auto_position_checkbox = QCheckBox("自動配置")
        self.position_x_spinbox = _spinbox(0.0, 100.0, decimals=1, suffix="%")
        self.position_y_spinbox = _spinbox(0.0, 100.0, decimals=1, suffix="%")
        self.scale_spinbox = _spinbox(10.0, 250.0, decimals=0, step=5.0, suffix="%")
        self.rotation_spinbox = _spinbox(-180.0, 180.0, decimals=1, suffix="°")
        self.opacity_spinbox = _spinbox(0.0, 100.0, decimals=0, step=5.0, suffix="%")
        character_form.addRow(self.auto_position_checkbox)
        character_form.addRow("X", self.position_x_spinbox)
        character_form.addRow("Y", self.position_y_spinbox)
        character_form.addRow("サイズ", self.scale_spinbox)
        character_form.addRow("回転", self.rotation_spinbox)
        character_form.addRow("不透明度", self.opacity_spinbox)
        self.apply_character_button = QPushButton("配置設定を適用")
        character_form.addRow(self.apply_character_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(9)
        layout.addWidget(self.title_label)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.asset_path_label)
        layout.addWidget(self.timing_group)
        layout.addWidget(self.audio_group)
        layout.addWidget(self.character_group)
        layout.addStretch(1)

        self.apply_timing_button.clicked.connect(self._emit_timing_edit)
        self.apply_audio_button.clicked.connect(self._emit_audio_edit)
        self.apply_character_button.clicked.connect(self._emit_character_edit)
        self.auto_position_checkbox.toggled.connect(
            self._on_auto_position_toggled
        )

        self.set_selection(None, None, None, None, selection_count=0)

    def set_selection(
        self,
        clip: TimelineClip | None,
        track: TimelineTrack | None,
        asset: ProjectAsset | None,
        asset_path: str | Path | None,
        *,
        selection_count: int = 1,
        local_time: float | None = None,
    ) -> None:
        """Update the displayed clip context; multiple selections stay read-only."""
        blockers = [
            QSignalBlocker(control)
            for control in (
                self.start_spinbox,
                self.duration_spinbox,
                self.source_in_spinbox,
                self.volume_spinbox,
                self.fade_in_spinbox,
                self.fade_out_spinbox,
                self.auto_position_checkbox,
                self.position_x_spinbox,
                self.position_y_spinbox,
                self.scale_spinbox,
                self.rotation_spinbox,
                self.opacity_spinbox,
            )
        ]

        self._clip_id = clip.id if clip is not None and selection_count == 1 else None
        if selection_count > 1:
            self.title_label.setText(f"{selection_count} 個のクリップを選択")
            self.summary_label.setText("複数選択中です。個別の設定を変更するには1つだけ選択してください。")
        elif clip is None:
            self.title_label.setText("クリップ未選択")
            self.summary_label.setText("タイムライン上のクリップを選択すると詳細を表示します。")
        else:
            kind_label = _KIND_LABELS.get(clip.kind, clip.kind)
            track_name = track.name if track is not None else "不明なトラック"
            lock_state = " · ロック中" if track is None or track.locked else ""
            self.title_label.setText(clip.name)
            self.summary_label.setText(
                f"{kind_label} · {track_name}{lock_state}\n"
                f"{clip.start:.2f} – {clip.end:.2f} 秒"
            )

        self.asset_path_label.setText(
            f"素材: {asset.name}\n{asset_path or asset.path}"
            if asset is not None else "素材参照なし"
        )

        editable = clip is not None and track is not None and not track.locked and selection_count == 1
        for control in (
            self.start_spinbox,
            self.duration_spinbox,
            self.source_in_spinbox,
            self.apply_timing_button,
        ):
            control.setEnabled(editable)
        self.audio_group.setVisible(bool(clip and clip.kind in {"audio", "voice"}))
        self.character_group.setVisible(bool(clip and clip.kind in {"video", "image", "character"}))
        for control in (
            self.volume_spinbox,
            self.fade_in_spinbox,
            self.fade_out_spinbox,
            self.apply_audio_button,
        ):
            control.setEnabled(editable and bool(clip and clip.kind in {"audio", "voice"}))
        for control in (
            self.auto_position_checkbox,
            self.position_x_spinbox,
            self.position_y_spinbox,
            self.scale_spinbox,
            self.rotation_spinbox,
            self.opacity_spinbox,
            self.apply_character_button,
        ):
            control.setEnabled(editable and bool(clip and clip.kind in {"video", "image", "character"}))

        if clip is not None:
            self.start_spinbox.setValue(clip.start)
            self.duration_spinbox.setValue(clip.duration)
            self.source_in_spinbox.setValue(clip.source_in)
            self.volume_spinbox.setValue(clip.volume * 100.0)
            self.fade_in_spinbox.setMaximum(clip.duration)
            self.fade_out_spinbox.setMaximum(clip.duration)
            self.fade_in_spinbox.setValue(clip.fade_in)
            self.fade_out_spinbox.setValue(clip.fade_out)
            keyframed_properties = {
                item.get("property", "volume") for item in clip.keyframes
            }
            keyed_position = bool(
                {"position_x", "position_y"} & keyframed_properties
            )
            automatic = (
                clip.position_x is None or clip.position_y is None
            ) and not keyed_position
            sample_time = min(max(0.0, float(local_time or 0.0)), clip.duration)
            position_x = (
                clip.keyframed_value("position_x", sample_time)
                if local_time is not None else
                0.5 if clip.position_x is None else clip.position_x
            )
            position_y = (
                clip.keyframed_value("position_y", sample_time)
                if local_time is not None else
                0.5 if clip.position_y is None else clip.position_y
            )
            self.auto_position_checkbox.setChecked(automatic)
            self.auto_position_checkbox.setEnabled(editable and not keyed_position)
            self.position_x_spinbox.setValue(position_x * 100.0)
            self.position_y_spinbox.setValue(position_y * 100.0)
            self.scale_spinbox.setValue(
                (clip.keyframed_value("scale", sample_time) if local_time is not None else clip.scale) * 100.0
            )
            self.rotation_spinbox.setValue(
                clip.keyframed_value("rotation_deg", sample_time)
                if local_time is not None else clip.rotation_deg
            )
            self.opacity_spinbox.setValue(
                (clip.keyframed_value("opacity", sample_time) if local_time is not None else clip.opacity) * 100.0
            )

        self._on_auto_position_toggled(self.auto_position_checkbox.isChecked())
        del blockers

    def _on_auto_position_toggled(self, automatic: bool) -> None:
        enabled = self._clip_id is not None and (
            self.auto_position_checkbox.isEnabled()
            or self.position_x_spinbox.isEnabled()
        )
        self.position_x_spinbox.setEnabled(enabled and not automatic)
        self.position_y_spinbox.setEnabled(enabled and not automatic)

    def _emit_timing_edit(self) -> None:
        if self._clip_id is None:
            return
        self.edit_requested.emit(self._clip_id, {
            "timing": {
                "start": self.start_spinbox.value(),
                "duration": self.duration_spinbox.value(),
                "source_in": self.source_in_spinbox.value(),
            }
        })

    def _emit_audio_edit(self) -> None:
        if self._clip_id is None:
            return
        self.edit_requested.emit(self._clip_id, {
            "audio": {
                "volume": self.volume_spinbox.value() / 100.0,
                "fade_in": self.fade_in_spinbox.value(),
                "fade_out": self.fade_out_spinbox.value(),
            }
        })

    def _emit_character_edit(self) -> None:
        if self._clip_id is None:
            return
        automatic = self.auto_position_checkbox.isChecked()
        self.edit_requested.emit(self._clip_id, {
            "character": {
                "position_x": None if automatic else self.position_x_spinbox.value() / 100.0,
                "position_y": None if automatic else self.position_y_spinbox.value() / 100.0,
                "scale": self.scale_spinbox.value() / 100.0,
                "rotation_deg": self.rotation_spinbox.value(),
                "opacity": self.opacity_spinbox.value() / 100.0,
            }
        })

"""Context-sensitive clip property inspector for Axral Cut Studio."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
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

        self.motion_group = QGroupBox("リップシンクMotionカーブ")
        motion_layout = QVBoxLayout(self.motion_group)
        self.motion_channel_combo = QComboBox()
        self.motion_channel_combo.addItem("口の開き", "mouth_openness")
        for vowel in ("A", "I", "U", "E", "O"):
            self.motion_channel_combo.addItem(f"母音 {vowel}", f"vowel:{vowel}")
        self.motion_points_list = QListWidget()
        self.motion_points_list.setMinimumHeight(90)
        self.motion_points_list.setMaximumHeight(160)
        self.motion_time_spinbox = _spinbox(0.0, 36000.0, decimals=3, step=0.033, suffix=" s")
        self.motion_value_spinbox = _spinbox(0.0, 1.0, decimals=3, step=0.05)
        motion_form = QFormLayout()
        motion_form.addRow("時間（素材内）", self.motion_time_spinbox)
        motion_form.addRow("値（0〜1）", self.motion_value_spinbox)
        motion_buttons = QHBoxLayout()
        self.motion_upsert_button = QPushButton("キー追加 / 更新")
        self.motion_delete_button = QPushButton("選択キーを削除")
        motion_buttons.addWidget(self.motion_upsert_button)
        motion_buttons.addWidget(self.motion_delete_button)
        self.motion_status_label = QLabel("Motionカーブを読み込んでいます。")
        self.motion_status_label.setObjectName("mutedLabel")
        self.motion_status_label.setWordWrap(True)
        motion_layout.addWidget(self.motion_channel_combo)
        motion_layout.addWidget(self.motion_points_list)
        motion_layout.addLayout(motion_form)
        motion_layout.addLayout(motion_buttons)
        motion_layout.addWidget(self.motion_status_label)
        self._motion_keyframes: list[dict] = []
        self._motion_loaded = False
        self._motion_editable = False
        self._motion_time = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(9)
        layout.addWidget(self.title_label)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.asset_path_label)
        layout.addWidget(self.timing_group)
        layout.addWidget(self.audio_group)
        layout.addWidget(self.character_group)
        layout.addWidget(self.motion_group)
        layout.addStretch(1)

        self.apply_timing_button.clicked.connect(self._emit_timing_edit)
        self.apply_audio_button.clicked.connect(self._emit_audio_edit)
        self.apply_character_button.clicked.connect(self._emit_character_edit)
        self.auto_position_checkbox.toggled.connect(
            self._on_auto_position_toggled
        )
        self.motion_channel_combo.currentIndexChanged.connect(
            self._refresh_motion_points
        )
        self.motion_points_list.currentRowChanged.connect(
            self._select_motion_point
        )
        self.motion_upsert_button.clicked.connect(self._emit_motion_upsert)
        self.motion_delete_button.clicked.connect(self._emit_motion_delete)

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
        motion_keyframes: list[dict] | None = None,
        motion_time: float | None = None,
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
                self.motion_channel_combo,
                self.motion_points_list,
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

        is_motion = bool(clip and clip.kind == "motion")
        self.motion_group.setVisible(is_motion)
        self._motion_keyframes = [
            dict(frame) for frame in (motion_keyframes or [])
        ]
        self._motion_loaded = motion_keyframes is not None
        self._motion_editable = bool(is_motion and editable and self._motion_loaded)
        self._motion_time = max(
            0.0, float(motion_time if motion_time is not None else local_time or 0.0)
        )
        self.motion_channel_combo.setEnabled(self._motion_loaded)
        self.motion_points_list.setEnabled(self._motion_loaded)
        self.motion_time_spinbox.setEnabled(self._motion_editable)
        self.motion_value_spinbox.setEnabled(self._motion_editable)
        self.motion_upsert_button.setEnabled(self._motion_editable)
        self.motion_delete_button.setEnabled(False)
        self.motion_status_label.setText(
            "曲線の編集には有効なMotion素材が必要です。"
            if not self._motion_loaded else
            "時間はMotion素材内の秒数です。選択したキーを編集できます。"
        )
        self.motion_time_spinbox.setValue(self._motion_time)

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
        self._refresh_motion_points()

    def _motion_channel_value(self, frame: dict, channel: str) -> float | None:
        if channel == "mouth_openness":
            value = frame.get("mouth_openness")
        elif channel.startswith("vowel:"):
            value = frame.get("vowels", {}).get(channel.partition(":")[2])
        else:
            value = None
        return None if value is None else float(value)

    def _refresh_motion_points(self, *_args) -> None:
        self.motion_points_list.clear()
        channel = self.motion_channel_combo.currentData()
        if not self._motion_loaded or not isinstance(channel, str):
            self.motion_status_label.setText("有効なMotionカーブを読み込めません。")
            self.motion_delete_button.setEnabled(False)
            return
        points = [
            (float(frame["time"]), value)
            for frame in self._motion_keyframes
            if (value := self._motion_channel_value(frame, channel)) is not None
        ]
        for timestamp, value in points:
            item = QListWidgetItem(f"{timestamp:.3f} s    {value:.3f}")
            item.setData(Qt.ItemDataRole.UserRole, (timestamp, value))
            self.motion_points_list.addItem(item)
        if points:
            selected_index = min(
                range(len(points)),
                key=lambda index: abs(points[index][0] - self._motion_time),
            )
            self.motion_points_list.setCurrentRow(selected_index)
            self.motion_status_label.setText(
                f"{len(points)} 個のキー · 選択して時間や値を変更できます。"
            )
        else:
            self.motion_time_spinbox.setValue(self._motion_time)
            self.motion_value_spinbox.setValue(0.0)
            self.motion_delete_button.setEnabled(False)
            self.motion_status_label.setText(
                "このカーブにキーはありません。時間と値を指定して追加できます。"
            )

    def _select_motion_point(self, row: int) -> None:
        item = self.motion_points_list.item(row) if row >= 0 else None
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(data, (tuple, list)) or len(data) != 2:
            self.motion_delete_button.setEnabled(False)
            return
        self.motion_time_spinbox.setValue(float(data[0]))
        self.motion_value_spinbox.setValue(float(data[1]))
        self.motion_delete_button.setEnabled(self._motion_editable)

    def _emit_motion_upsert(self) -> None:
        if self._clip_id is None or not self._motion_editable:
            return
        item = self.motion_points_list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        source_time = float(data[0]) if isinstance(data, (tuple, list)) and len(data) == 2 else None
        self.edit_requested.emit(self._clip_id, {
            "motion_keyframe": {
                "action": "upsert",
                "channel": self.motion_channel_combo.currentData(),
                "source_time": source_time,
                "time": self.motion_time_spinbox.value(),
                "value": self.motion_value_spinbox.value(),
            }
        })

    def _emit_motion_delete(self) -> None:
        if self._clip_id is None or not self._motion_editable:
            return
        item = self.motion_points_list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(data, (tuple, list)) or len(data) != 2:
            return
        self.edit_requested.emit(self._clip_id, {
            "motion_keyframe": {
                "action": "delete",
                "channel": self.motion_channel_combo.currentData(),
                "source_time": float(data[0]),
                "time": float(data[0]),
                "value": float(data[1]),
            }
        })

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

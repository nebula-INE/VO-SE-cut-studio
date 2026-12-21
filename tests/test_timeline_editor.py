from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from timeline_editor import TimelineCanvas, TimelineEditorWidget
from timeline_model import TimelineError, TimelineModel


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    # Release every top-level test widget while QApplication is still alive.
    # This avoids PySide6's shared-QObject teardown abort on macOS runners.
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _model_with_locked_clip():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    track.locked = True
    clip = model.add_clip(
        track.id, "video", "locked.mov", 5.0, asset_id="video-asset"
    )
    return model, track, clip


def test_locked_track_clip_cannot_be_deleted_with_keyboard(qapp):
    model, _, clip = _model_with_locked_clip()
    canvas = TimelineCanvas(model)
    canvas._set_selected_clip(clip.id)

    event = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Delete,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.keyPressEvent(event)

    assert model.get_clip(clip.id) is not None


def test_locked_track_disables_split_and_delete_actions(qapp):
    model, _, clip = _model_with_locked_clip()
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(clip.id)
    editor._on_selection_changed(clip.id)

    assert not editor.split_button.isEnabled()
    assert not editor.delete_button.isEnabled()


def test_locked_track_cannot_be_split_or_deleted_from_toolbar(qapp):
    model, _, clip = _model_with_locked_clip()
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(clip.id)
    editor.canvas.set_playhead(2.5)

    editor.split_selected_at_playhead()
    editor.delete_selected()

    assert len(model.clips) == 1
    assert model.get_clip(clip.id) is not None


def test_timeline_transport_buttons_emit_start_pause_and_stop_requests(qapp):
    editor = TimelineEditorWidget(TimelineModel.create_default())
    requests = []
    editor.playback_toggle_requested.connect(lambda: requests.append("toggle"))
    editor.playback_stop_requested.connect(lambda: requests.append("stop"))

    editor.playback_button.click()
    editor.set_playback_state(True)
    assert editor.playback_button.text() == "Ⅱ 一時停止"
    editor.playback_button.click()
    editor.stop_playback_button.click()

    assert requests == ["toggle", "toggle", "stop"]
    editor.close()
    editor.deleteLater()



def test_audio_clip_controls_edit_volume_and_fades(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id, "voice", "narration.wav", 4.0, asset_id="voice",
        volume=0.8, fade_in=0.5, fade_out=1.0,
    )
    editor = TimelineEditorWidget(model)

    editor.canvas._set_selected_clip(clip.id)
    assert editor.volume_spinbox.isEnabled()
    assert editor.fade_in_spinbox.value() == 0.5
    assert editor.fade_out_spinbox.value() == 1.0

    editor.volume_spinbox.setValue(55.0)
    editor.fade_in_spinbox.setValue(0.75)
    editor.fade_out_spinbox.setValue(1.25)

    assert clip.volume == 0.55
    assert clip.fade_in == 0.75
    assert clip.fade_out == 1.25

    editor.close()
    editor.deleteLater()


def test_audio_clip_controls_are_disabled_for_video_and_locked_audio(qapp):
    model = TimelineModel.create_default()
    video_track = next(item for item in model.tracks if item.kind == "video")
    audio_track = next(item for item in model.tracks if item.kind == "audio")
    video = model.add_clip(video_track.id, "video", "scene.mp4", 2.0, asset_id="video")
    audio = model.add_clip(audio_track.id, "audio", "music.wav", 2.0, asset_id="music")
    editor = TimelineEditorWidget(model)

    editor.canvas._set_selected_clip(video.id)
    assert not editor.volume_spinbox.isEnabled()

    audio_track.locked = True
    editor.canvas._set_selected_clip(audio.id)
    assert not editor.volume_spinbox.isEnabled()

    editor.close()
    editor.deleteLater()



def test_character_transform_controls_edit_selected_character_clip(qapp):
    model = TimelineModel.create_default()
    overlay = next(item for item in model.tracks if item.kind == "overlay")
    clip = model.add_clip(
        overlay.id, "character", "actor", 2.0, asset_id="actor.vrm"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(clip.id)

    assert editor.auto_character_position_checkbox.isEnabled()
    assert editor.auto_character_position_checkbox.isChecked()
    assert not editor.position_x_spinbox.isEnabled()

    editor.auto_character_position_checkbox.setChecked(False)
    editor.position_x_spinbox.setValue(25.0)
    editor.position_y_spinbox.setValue(70.0)
    editor.character_scale_spinbox.setValue(135.0)
    editor.character_rotation_spinbox.setValue(-22.5)

    assert clip.position_x == pytest.approx(0.25)
    assert clip.position_y == pytest.approx(0.70)
    assert clip.scale == pytest.approx(1.35)
    assert clip.rotation_deg == pytest.approx(-22.5)

    editor.close()
    editor.deleteLater()


def test_visual_transform_controls_support_video_and_remain_disabled_on_locked_tracks(qapp):
    model = TimelineModel.create_default()
    video_track = next(item for item in model.tracks if item.kind == "video")
    overlay = next(item for item in model.tracks if item.kind == "overlay")
    video = model.add_clip(video_track.id, "video", "scene", 2.0, asset_id="scene.mp4")
    actor = model.add_clip(overlay.id, "character", "actor", 2.0, asset_id="actor.vrm")
    editor = TimelineEditorWidget(model)

    editor.canvas._set_selected_clip(video.id)
    assert editor.auto_character_position_checkbox.isEnabled()
    editor.auto_character_position_checkbox.setChecked(False)
    editor.position_x_spinbox.setValue(25.0)
    assert video.position_x == pytest.approx(0.25)

    overlay.locked = True
    editor.canvas._set_selected_clip(actor.id)
    assert not editor.auto_character_position_checkbox.isEnabled()

    editor.close()
    editor.deleteLater()



def test_beat_grid_config_draws_grid_and_snaps_clips_to_beats(qapp):
    editor = TimelineEditorWidget(TimelineModel.create_default())
    editor.set_beat_grid_config({
        "bpm": 120.0,
        "offset_seconds": 0.25,
        "beats_per_bar": 4,
        "snap_to_beats": True,
    })

    assert editor.beat_snap_checkbox.isEnabled()
    assert editor.beat_snap_checkbox.isChecked()
    assert editor.canvas._snap_time(1.22) == pytest.approx(1.25)
    assert editor.beat_grid_config["bpm"] == pytest.approx(120.0)

    editor.beat_snap_checkbox.setChecked(False)
    assert not editor.canvas.snap_to_beats
    assert editor.canvas._snap_time(1.23) == pytest.approx(37.0 / 30.0)
    assert editor.beat_grid_config["snap_to_beats"] is False

    editor.set_beat_grid_config(None)
    assert not editor.beat_snap_checkbox.isEnabled()
    assert editor.beat_grid_config is None
    editor.close()
    editor.deleteLater()


def test_invalid_beat_grid_config_is_ignored_safely(qapp):
    editor = TimelineEditorWidget(TimelineModel.create_default())
    editor.set_beat_grid_config({
        "bpm": 0,
        "offset_seconds": float("nan"),
        "beats_per_bar": 4,
        "snap_to_beats": True,
    })

    assert editor.beat_grid_config is None
    assert not editor.beat_snap_checkbox.isEnabled()
    editor.close()
    editor.deleteLater()



def test_keyboard_clip_nudge_uses_beat_grid_only_when_enabled(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    clip = model.add_clip(track.id, "video", "scene.mov", 5.0, asset_id="scene")
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(clip.id)

    event = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Right,
        Qt.KeyboardModifier.NoModifier,
    )
    editor.canvas.keyPressEvent(event)
    assert clip.start == pytest.approx(1.0 / model.frame_rate)

    model.move_clip(clip.id, 0.0, snap_seconds=0.0)
    editor.set_beat_grid_config({
        "bpm": 120.0,
        "offset_seconds": 0.0,
        "beats_per_bar": 4,
        "snap_to_beats": True,
    })
    editor.canvas.keyPressEvent(event)
    assert clip.start == pytest.approx(0.5)

    editor.close()
    editor.deleteLater()



def test_frame_snap_can_be_disabled_and_clip_edges_magnetically_snap(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    model.add_clip(track.id, "video", "first", 1.0, start=1.0, asset_id="first")
    second = model.add_clip(track.id, "video", "second", 1.0, start=3.0, asset_id="second")
    editor = TimelineEditorWidget(model)

    assert editor.canvas._snap_time(1.94, exclude_clip_id=second.id) == pytest.approx(2.0)
    editor.frame_snap_checkbox.setChecked(False)
    assert editor.canvas._snap_time(1.234, exclude_clip_id=second.id) == pytest.approx(1.234)

    editor.close()
    editor.deleteLater()


def test_timeline_undo_redo_restores_edits_without_replacing_model_object(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    editor = TimelineEditorWidget(model)
    original_model = editor.model

    clip = editor.add_clip(track.id, "video", "scene", 2.0, start=1.0, asset_id="scene")
    editor.model.move_clip(clip.id, 2.0, snap_seconds=0.0)
    editor.changed.emit()
    assert editor.model.get_clip(clip.id).start == pytest.approx(2.0)

    editor.undo()
    assert editor.model is original_model
    assert editor.model.get_clip(clip.id).start == pytest.approx(1.0)
    editor.redo()
    assert editor.model.get_clip(clip.id).start == pytest.approx(2.0)
    editor.undo()
    editor.undo()
    assert editor.model.get_clip(clip.id) is None

    editor.close()
    editor.deleteLater()



def test_multi_selection_keyboard_nudge_moves_all_selected_clips(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    first = model.add_clip(track.id, "video", "first", 1.0, start=1.0, asset_id="first")
    second = model.add_clip(track.id, "video", "second", 1.0, start=3.0, asset_id="second")
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selection({first.id, second.id}, first.id)

    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    editor.canvas.keyPressEvent(event)

    assert first.start == pytest.approx(1.0 + 1.0 / 30.0)
    assert second.start == pytest.approx(3.0 + 1.0 / 30.0)
    assert len(editor.canvas.selected_clip_ids) == 2
    assert not editor.split_button.isEnabled()
    assert editor.delete_button.isEnabled()

    editor.close()
    editor.deleteLater()


def test_multi_delete_skips_locked_tracks_and_undo_restores_removable_clips(qapp):
    model = TimelineModel.create_default()
    video = next(item for item in model.tracks if item.kind == "video")
    audio = next(item for item in model.tracks if item.kind == "audio")
    locked = model.add_clip(video.id, "video", "locked", 1.0, asset_id="locked")
    unlocked = model.add_clip(audio.id, "audio", "unlocked", 1.0, asset_id="unlocked")
    video.locked = True
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selection({locked.id, unlocked.id}, unlocked.id)

    editor.delete_selected()

    assert model.get_clip(locked.id) is not None
    assert model.get_clip(unlocked.id) is None
    editor.undo()
    assert model.get_clip(unlocked.id) is not None

    editor.close()
    editor.deleteLater()


def test_ripple_delete_button_shifts_following_clip_and_undo_restores_it(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    removed = model.add_clip(track.id, "video", "removed", 2.0, start=1.0, asset_id="removed")
    following = model.add_clip(track.id, "video", "following", 1.0, start=5.0, asset_id="following")
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(removed.id)

    editor.ripple_delete_selected()

    assert model.get_clip(removed.id) is None
    assert model.get_clip(following.id).start == pytest.approx(3.0)
    editor.undo()
    assert model.get_clip(removed.id) is not None
    assert model.get_clip(following.id).start == pytest.approx(5.0)

    editor.close()
    editor.deleteLater()


def test_track_lock_toggles_from_selected_track_and_is_undoable(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    editor = TimelineEditorWidget(model)
    editor.canvas.selected_track_id = track.id
    editor._on_track_selection_changed(track.id)

    editor.toggle_selected_track_lock()
    assert track.locked
    assert editor.track_lock_button.text() == "トラックをロック解除"

    editor.undo()
    assert not model.get_track(track.id).locked
    editor.redo()
    assert model.get_track(track.id).locked

    editor.close()
    editor.deleteLater()


def test_ripple_trim_shifts_following_clips_and_is_undoable(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    current = model.add_clip(track.id, "video", "current", 2.0, start=1.0, asset_id="current")
    following = model.add_clip(track.id, "video", "following", 1.0, start=3.0, asset_id="following")
    editor = TimelineEditorWidget(model)
    editor.ripple_edit_checkbox.setChecked(True)
    editor.canvas._drag_clip_id = current.id
    editor.canvas._original_duration = current.duration
    editor.canvas._ripple_originals = {following.id: following.start}

    editor.canvas._apply_ripple_trim(current.id, 1.5)
    editor.changed.emit()

    assert current.duration == pytest.approx(1.5)
    assert following.start == pytest.approx(2.5)
    editor.undo()
    assert model.get_clip(current.id).duration == pytest.approx(2.0)
    assert model.get_clip(following.id).start == pytest.approx(3.0)

    editor.close()
    editor.deleteLater()



def test_ctrl_and_shift_select_clips_on_same_track(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    first = model.add_clip(track.id, "video", "first", 1.0, start=0.0, asset_id="first")
    second = model.add_clip(track.id, "video", "second", 1.0, start=2.0, asset_id="second")
    third = model.add_clip(track.id, "video", "third", 1.0, start=4.0, asset_id="third")
    editor = TimelineEditorWidget(model)

    editor.canvas._select_clip_with_modifiers(first, Qt.KeyboardModifier.NoModifier)
    editor.canvas._select_clip_with_modifiers(third, Qt.KeyboardModifier.ControlModifier)
    assert editor.canvas.selected_clip_ids == {first.id, third.id}

    editor.canvas._select_clip_with_modifiers(third, Qt.KeyboardModifier.ShiftModifier)
    assert editor.canvas.selected_clip_ids == {first.id, second.id, third.id}
    assert editor.selected_clip_id == third.id

    editor.close()
    editor.deleteLater()


def test_locked_track_cannot_be_group_moved():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    first = model.add_clip(track.id, "video", "first", 1.0, asset_id="first")
    second = model.add_clip(track.id, "video", "second", 1.0, start=2.0, asset_id="second")
    track.locked = True

    with pytest.raises(TimelineError, match="Locked tracks"):
        model.move_clips({
            first.id: (1.0, track.id),
            second.id: (3.0, track.id),
        })



def test_beat_grid_snap_takes_priority_over_magnetic_clip_edges(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    model.add_clip(track.id, "video", "magnet", 0.5, start=1.26, asset_id="magnet")
    editor = TimelineEditorWidget(model)
    editor.set_beat_grid_config({
        "bpm": 120.0,
        "offset_seconds": 0.0,
        "beats_per_bar": 4,
        "snap_to_beats": True,
    })

    assert editor.canvas._snap_time(1.22) == pytest.approx(1.0)

    editor.close()
    editor.deleteLater()


def test_undo_redo_history_obeys_a_total_snapshot_memory_budget(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    editor = TimelineEditorWidget(model)
    editor.canvas.selected_track_id = track.id
    editor._on_track_selection_changed(track.id)
    editor._history_byte_limit = editor._history_current_size * 2

    editor.toggle_selected_track_lock()
    editor.toggle_selected_track_lock()
    editor.toggle_selected_track_lock()

    assert editor._undo_history
    assert editor._undo_history_bytes <= editor._history_byte_limit
    assert len(editor._undo_history) == len(editor._undo_history_sizes)

    editor.undo()
    assert model.get_track(track.id).locked is False
    assert editor._redo_history_bytes <= editor._history_byte_limit
    editor.redo()
    assert model.get_track(track.id).locked is True

    editor.close()
    editor.deleteLater()


def test_replacing_timeline_model_clears_snapshot_memory_accounting(qapp):
    editor = TimelineEditorWidget(TimelineModel.create_default())
    track = next(item for item in editor.model.tracks if item.kind == "video")
    editor.canvas.selected_track_id = track.id
    editor._on_track_selection_changed(track.id)
    editor.toggle_selected_track_lock()

    assert editor._undo_history
    editor.set_model(TimelineModel.create_default())

    assert editor._undo_history == []
    assert editor._redo_history == []
    assert editor._undo_history_bytes == 0
    assert editor._redo_history_bytes == 0
    assert editor._undo_history_sizes == []
    assert editor._redo_history_sizes == []
    assert not editor.undo_button.isEnabled()
    assert not editor.redo_button.isEnabled()

    editor.close()
    editor.deleteLater()



def test_external_inspector_edits_are_recorded_in_timeline_undo_history(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    clip = model.add_clip(track.id, "video", "scene.mp4", 3.0, asset_id="scene")
    editor = TimelineEditorWidget(model)

    model.move_clip(clip.id, 4.0, snap_seconds=None)
    editor.commit_external_edit()

    assert clip.start == 4.0
    assert editor.undo_button.isEnabled()

    editor.undo()
    assert model.get_clip(clip.id).start == 0.0

    editor.redo()
    assert model.get_clip(clip.id).start == 4.0

    editor.close()
    editor.deleteLater()



def test_audio_volume_keyframe_controls_add_remove_and_undo(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(track.id, "audio", "music", 3.0, asset_id="music")
    clip_id = clip.id
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(clip_id)
    editor.set_playhead(1.0)
    assert editor.add_keyframe_button.isEnabled()
    editor.keyframe_value_spinbox.setValue(35.0)
    editor.keyframe_interpolation_combo.setCurrentIndex(2)
    editor.add_keyframe_button.click()
    keyframes = editor.model.get_clip(clip_id).keyframes
    assert len(keyframes) == 1
    assert keyframes[0]["time"] == pytest.approx(1.0)
    assert keyframes[0]["value"] == pytest.approx(0.35)
    assert keyframes[0]["interpolation"] == "ease_in_out"

    editor.undo()
    assert editor.model.get_clip(clip_id).keyframes == []
    editor.redo()
    assert len(editor.model.get_clip(clip_id).keyframes) == 1
    editor.remove_keyframe_button.click()
    assert editor.model.get_clip(clip_id).keyframes == []
    editor.close()
    editor.deleteLater()


def test_audio_volume_keyframe_controls_disable_outside_clip_and_on_locked_track(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(track.id, "audio", "music", 2.0, start=1.0, asset_id="music")
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selected_clip(clip.id)
    editor.set_playhead(0.5)
    assert not editor.add_keyframe_button.isEnabled()
    editor.set_playhead(1.5)
    assert editor.add_keyframe_button.isEnabled()
    track.locked = True
    editor._on_selection_changed(clip.id)
    assert not editor.add_keyframe_button.isEnabled()
    editor.close()
    editor.deleteLater()



def test_external_toolbar_mode_exposes_native_editing_controls(qapp):
    editor = TimelineEditorWidget(
        TimelineModel.create_default(), external_toolbar=True
    )

    groups = editor.workspace_toolbar_groups()
    controls = [control for group in groups for control in group]

    assert len(groups) == 6
    assert editor.playback_button in controls
    assert editor.split_button in controls
    assert editor.undo_button in controls
    assert editor.redo_button in controls
    assert editor.track_lock_button in controls
    assert editor.layout().count() == 4
    assert editor.playback_button.parent() is None

    editor.close()
    editor.deleteLater()


def test_clip_property_rows_only_show_for_matching_selection(qapp):
    model = TimelineModel.create_default()
    audio_track = next(item for item in model.tracks if item.kind == "audio")
    video_track = next(item for item in model.tracks if item.kind == "video")
    audio = model.add_clip(audio_track.id, "audio", "music.wav", 3.0, asset_id="music")
    video = model.add_clip(video_track.id, "video", "scene.mp4", 3.0, asset_id="scene")
    editor = TimelineEditorWidget(model)

    assert editor.audio_controls_widget.isHidden()
    assert editor.keyframe_controls_widget.isHidden()
    assert editor.character_controls_widget.isHidden()

    editor.canvas._set_selected_clip(audio.id)
    assert not editor.audio_controls_widget.isHidden()
    assert not editor.keyframe_controls_widget.isHidden()
    assert editor.character_controls_widget.isHidden()

    editor.canvas._set_selected_clip(video.id)
    assert editor.audio_controls_widget.isHidden()
    assert not editor.keyframe_controls_widget.isHidden()
    assert not editor.character_controls_widget.isHidden()

    editor.canvas._set_selection(set(), None)
    assert editor.audio_controls_widget.isHidden()
    assert editor.keyframe_controls_widget.isHidden()
    assert editor.character_controls_widget.isHidden()

    editor.close()
    editor.deleteLater()

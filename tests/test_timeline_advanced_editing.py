from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from timeline_editor import TimelineEditorWidget
from timeline_model import TimelineError, TimelineModel


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def _mouse_event(
    event_type, x: float, y: float, button, buttons,
    modifiers=Qt.KeyboardModifier.NoModifier,
) -> QMouseEvent:
    return QMouseEvent(
        event_type,
        QPointF(x, y),
        button,
        buttons,
        modifiers,
    )


def _drag_clip_to_track(editor: TimelineEditorWidget, clip, target_track) -> None:
    canvas = editor.canvas
    rect = canvas._clip_rect(clip)
    assert rect is not None
    x = rect.center().x()
    source_y = rect.center().y()
    target_index = editor.model.tracks.index(target_track)
    target_y = (
        canvas.RULER_HEIGHT
        + target_index * canvas.ROW_HEIGHT
        + canvas.CLIP_INSET
        + canvas.CLIP_HEIGHT / 2
    )
    canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        x, source_y,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
    ))
    canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        x, target_y,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
    ))
    canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        x, target_y,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
    ))


def test_group_ids_round_trip_and_plain_click_selects_all_members(qapp):
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 2.0, start=1.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "music", 3.0, start=4.0, asset_id="music")

    grouped = model.group_clips({first.id, second.id})
    assert len(grouped) == 2
    assert first.group_id is not None
    assert first.group_id == second.group_id

    restored = TimelineModel.from_dict(model.to_dict())
    restored_first = restored.get_clip(first.id)
    restored_second = restored.get_clip(second.id)
    assert restored_first is not None and restored_second is not None
    assert restored_first.group_id == restored_second.group_id == first.group_id

    editor = TimelineEditorWidget(restored)
    editor.canvas._select_clip_with_modifiers(
        restored_first, Qt.KeyboardModifier.NoModifier
    )
    assert editor.canvas.selected_clip_ids == {first.id, second.id}
    assert editor.ungroup_button.isEnabled()

    editor.close()
    editor.deleteLater()


def test_splitting_a_grouped_clip_keeps_both_parts_in_the_group():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    first = model.add_clip(track.id, "video", "first", 4.0, asset_id="first")
    sibling = model.add_clip(track.id, "video", "sibling", 2.0, start=5.0, asset_id="sibling")
    group_id = model.group_clips({first.id, sibling.id})[0].group_id

    left, right = model.split_clip(first.id, 2.0)

    assert left.group_id == right.group_id == sibling.group_id == group_id
    assert len(model._expand_grouped_clip_ids({right.id})) == 3


def test_duplicate_one_group_member_duplicates_whole_group_and_preserves_properties():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(
        video.id, "video", "scene", 2.0, start=1.0, source_in=0.5, asset_id="scene"
    )
    second = model.add_clip(
        audio.id, "audio", "music", 3.0, start=4.0, source_in=1.0,
        asset_id="music", volume=0.65, fade_in=0.2, fade_out=0.6,
    )
    model.group_clips({first.id, second.id})

    duplicated = model.duplicate_clips({first.id})

    assert len(duplicated) == 2
    copies = {clip.kind: clip for clip in duplicated}
    assert copies["video"].start == pytest.approx(7.0)
    assert copies["audio"].start == pytest.approx(10.0)
    assert copies["video"].source_in == pytest.approx(0.5)
    assert copies["audio"].volume == pytest.approx(0.65)
    assert copies["audio"].fade_in == pytest.approx(0.2)
    assert copies["audio"].fade_out == pytest.approx(0.6)
    assert copies["video"].group_id == copies["audio"].group_id
    assert copies["video"].group_id != first.group_id
    assert copies["video"].auto_generated is False


def test_group_and_ungroup_are_atomic_when_a_selected_track_is_locked():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    first = model.add_clip(video.id, "video", "first", 1.0, asset_id="first")
    second = model.add_clip(video.id, "video", "second", 1.0, start=2.0, asset_id="second")
    video.locked = True

    with pytest.raises(TimelineError, match="Track is locked"):
        model.group_clips({first.id, second.id})
    assert first.group_id is None
    assert second.group_id is None

    video.locked = False
    model.group_clips({first.id, second.id})
    video.locked = True
    with pytest.raises(TimelineError, match="Track is locked"):
        model.ungroup_clips({first.id})
    assert first.group_id == second.group_id


def test_editor_duplicate_group_and_ungroup_are_undoable(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    first = model.add_clip(track.id, "video", "first", 1.0, start=1.0, asset_id="first")
    second = model.add_clip(track.id, "video", "second", 1.0, start=3.0, asset_id="second")
    editor = TimelineEditorWidget(model)
    editor.canvas._set_selection({first.id, second.id}, first.id)

    editor.group_selected()
    original_group = model.get_clip(first.id).group_id
    assert original_group is not None
    editor.undo()
    assert model.get_clip(first.id).group_id is None
    assert model.get_clip(second.id).group_id is None
    editor.redo()
    assert model.get_clip(first.id).group_id == model.get_clip(second.id).group_id == original_group

    current_first = model.get_clip(first.id)
    editor.canvas._select_clip_with_modifiers(current_first, Qt.KeyboardModifier.NoModifier)
    editor.duplicate_selected()
    copies = [clip for clip in model.clips if clip.id not in {first.id, second.id}]
    assert len(copies) == 2
    assert copies[0].group_id == copies[1].group_id
    assert copies[0].group_id != original_group
    editor.undo()
    assert len(model.clips) == 2

    current_first = model.get_clip(first.id)
    editor.canvas._select_clip_with_modifiers(current_first, Qt.KeyboardModifier.NoModifier)
    editor.ungroup_selected()
    assert model.get_clip(first.id).group_id is None
    assert model.get_clip(second.id).group_id is None
    editor.undo()
    assert model.get_clip(first.id).group_id == model.get_clip(second.id).group_id == original_group

    editor.close()
    editor.deleteLater()


def test_drag_drop_moves_single_clip_to_compatible_track_and_is_undoable(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    source_track = next(track for track in model.tracks if track.kind == "video")
    destination_track = model.add_track("Video 2", "video")
    clip = model.add_clip(
        source_track.id, "video", "scene", 2.0, start=2.0, asset_id="scene"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 700)

    _drag_clip_to_track(editor, clip, destination_track)

    assert clip.track_id == destination_track.id
    editor.undo()
    assert model.get_clip(clip.id).track_id == source_track.id

    editor.close()
    editor.deleteLater()


def test_drag_drop_rejects_incompatible_track_without_partial_move(qapp):
    model = TimelineModel.create_default()
    source_track = next(track for track in model.tracks if track.kind == "video")
    destination_track = next(track for track in model.tracks if track.kind == "audio")
    clip = model.add_clip(
        source_track.id, "video", "scene", 2.0, start=2.0, asset_id="scene"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 700)

    _drag_clip_to_track(editor, clip, destination_track)

    assert clip.track_id == source_track.id
    assert not editor.undo_button.isEnabled()

    editor.close()
    editor.deleteLater()


def test_invalid_track_drop_after_valid_preview_cancels_entire_drag(qapp):
    model = TimelineModel.create_default()
    source_track = next(track for track in model.tracks if track.kind == "video")
    valid_track = model.add_track("Video 2", "video")
    invalid_track = next(track for track in model.tracks if track.kind == "audio")
    clip = model.add_clip(
        source_track.id, "video", "generated scene", 2.0,
        start=2.0, asset_id="generated-scene",
    )
    clip.auto_generated = True
    editor = TimelineEditorWidget(model)
    canvas = editor.canvas
    canvas.resize(1500, 700)
    rect = canvas._clip_rect(clip)
    assert rect is not None
    x = rect.center().x()
    source_y = rect.center().y()

    def track_center_y(track):
        index = model.tracks.index(track)
        return (
            canvas.RULER_HEIGHT
            + index * canvas.ROW_HEIGHT
            + canvas.CLIP_INSET
            + canvas.CLIP_HEIGHT / 2
        )

    canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        x, source_y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        x, track_center_y(valid_track),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
    ))
    assert clip.track_id == valid_track.id

    canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        x, track_center_y(invalid_track),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
    ))
    assert canvas._drop_target_track_id == invalid_track.id
    assert not canvas._drop_target_valid

    canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        x, track_center_y(invalid_track),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))

    assert clip.track_id == source_track.id
    assert clip.start == pytest.approx(2.0)
    assert clip.auto_generated is True
    assert not editor.undo_button.isEnabled()

    editor.close()
    editor.deleteLater()


def test_clicking_clip_without_drag_preserves_auto_generated_flag(qapp):
    model = TimelineModel.create_default()
    source_track = next(track for track in model.tracks if track.kind == "video")
    clip = model.add_clip(
        source_track.id, "video", "generated scene", 2.0,
        start=2.0, asset_id="generated-scene",
    )
    clip.auto_generated = True
    editor = TimelineEditorWidget(model)
    canvas = editor.canvas
    canvas.resize(1500, 700)
    rect = canvas._clip_rect(clip)
    assert rect is not None
    x = rect.center().x()
    y = rect.center().y()

    canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))

    assert clip.auto_generated is True
    assert clip.start == pytest.approx(2.0)
    assert clip.track_id == source_track.id
    assert not editor.undo_button.isEnabled()

    editor.close()
    editor.deleteLater()


def test_invalid_release_position_cancels_without_final_move_event(qapp):
    model = TimelineModel.create_default()
    source_track = next(track for track in model.tracks if track.kind == "video")
    valid_track = model.add_track("Video 2", "video")
    invalid_track = next(track for track in model.tracks if track.kind == "audio")
    clip = model.add_clip(
        source_track.id, "video", "generated scene", 2.0,
        start=2.0, asset_id="generated-scene",
    )
    clip.auto_generated = True
    editor = TimelineEditorWidget(model)
    canvas = editor.canvas
    canvas.resize(1500, 700)
    rect = canvas._clip_rect(clip)
    assert rect is not None
    x = rect.center().x()
    source_y = rect.center().y()

    def track_center_y(track):
        index = model.tracks.index(track)
        return (
            canvas.RULER_HEIGHT
            + index * canvas.ROW_HEIGHT
            + canvas.CLIP_INSET
            + canvas.CLIP_HEIGHT / 2
        )

    original_start = clip.start
    canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        x, source_y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        x + 180.0, track_center_y(valid_track),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
    ))
    assert clip.track_id == valid_track.id
    assert clip.start > original_start

    # The release event itself lands on an incompatible track. No final
    # mouse-move event is delivered for this position.
    canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        x + 260.0, track_center_y(invalid_track),
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))

    assert clip.track_id == source_track.id
    assert clip.start == pytest.approx(original_start)
    assert clip.auto_generated is True
    assert not editor.undo_button.isEnabled()

    editor.close()
    editor.deleteLater()


def test_multi_select_drag_drop_moves_all_clips_by_same_track_offset(qapp):
    model = TimelineModel.create_default()
    source_track = next(track for track in model.tracks if track.kind == "video")
    destination_track = model.add_track("Video 2", "video")
    first = model.add_clip(source_track.id, "video", "first", 1.0, start=1.0, asset_id="first")
    second = model.add_clip(source_track.id, "video", "second", 1.0, start=3.0, asset_id="second")
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 700)
    editor.canvas._set_selection({first.id, second.id}, first.id)

    _drag_clip_to_track(editor, first, destination_track)

    assert first.track_id == destination_track.id
    assert second.track_id == destination_track.id
    assert second.start - first.start == pytest.approx(2.0)
    editor.undo()
    assert model.get_clip(first.id).track_id == source_track.id
    assert model.get_clip(second.id).track_id == source_track.id

    editor.close()
    editor.deleteLater()



def test_dragging_empty_timeline_marquee_selects_clips_across_tracks(qapp):
    model = TimelineModel.create_default()
    video_track = next(track for track in model.tracks if track.kind == "video")
    audio_track = next(track for track in model.tracks if track.kind == "audio")
    video_clip = model.add_clip(
        video_track.id, "video", "scene", 1.0, start=2.0, asset_id="scene"
    )
    audio_clip = model.add_clip(
        audio_track.id, "audio", "music", 1.0, start=4.0, asset_id="music"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 700)

    first_row = min(
        model.tracks.index(video_track), model.tracks.index(audio_track)
    )
    last_row = max(
        model.tracks.index(video_track), model.tracks.index(audio_track)
    )
    start_x = editor.canvas.LABEL_WIDTH + 0.5 * editor.canvas.pixels_per_second
    end_x = editor.canvas.LABEL_WIDTH + 5.5 * editor.canvas.pixels_per_second
    start_y = (
        editor.canvas.RULER_HEIGHT
        + first_row * editor.canvas.ROW_HEIGHT
        + 2.0
    )
    end_y = (
        editor.canvas.RULER_HEIGHT
        + (last_row + 1) * editor.canvas.ROW_HEIGHT
        - 2.0
    )

    editor.canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        start_x, start_y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    editor.canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        end_x, end_y,
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
    ))
    assert editor.canvas.selected_clip_ids == {video_clip.id, audio_clip.id}
    editor.canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        end_x, end_y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))
    assert editor.canvas._marquee_rect is None

    editor.close()
    editor.deleteLater()


def test_ctrl_dragging_empty_timeline_adds_to_existing_selection(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    existing = model.add_clip(
        track.id, "video", "existing", 0.5, start=0.0, asset_id="existing"
    )
    target = model.add_clip(
        track.id, "video", "target", 1.0, start=3.0, asset_id="target"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 500)
    editor.canvas._set_selection({existing.id}, existing.id)

    row = model.tracks.index(track)
    start_x = editor.canvas.LABEL_WIDTH + 1.0 * editor.canvas.pixels_per_second
    end_x = editor.canvas.LABEL_WIDTH + 4.5 * editor.canvas.pixels_per_second
    start_y = (
        editor.canvas.RULER_HEIGHT
        + row * editor.canvas.ROW_HEIGHT
        + 2.0
    )
    end_y = (
        editor.canvas.RULER_HEIGHT
        + (row + 1) * editor.canvas.ROW_HEIGHT
        - 2.0
    )
    control = Qt.KeyboardModifier.ControlModifier

    editor.canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        start_x, start_y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, control,
    ))
    editor.canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        end_x, end_y,
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, control,
    ))
    editor.canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        end_x, end_y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, control,
    ))

    assert editor.canvas.selected_clip_ids == {existing.id, target.id}
    editor.close()
    editor.deleteLater()


def test_click_empty_timeline_seeks_and_clears_selection(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    clip = model.add_clip(
        track.id, "video", "scene", 1.0, start=0.0, asset_id="scene"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 500)
    editor.canvas._set_selection({clip.id}, clip.id)

    x = editor.canvas.LABEL_WIDTH + 6.0 * editor.canvas.pixels_per_second
    row = model.tracks.index(track)
    y = (
        editor.canvas.RULER_HEIGHT
        + row * editor.canvas.ROW_HEIGHT
        + editor.canvas.ROW_HEIGHT / 2
    )
    editor.canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    editor.canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))

    assert editor.canvas.playhead_seconds == pytest.approx(6.0)
    assert editor.canvas.selected_clip_ids == set()
    assert editor.canvas._marquee_rect is None
    editor.close()
    editor.deleteLater()


def test_marquee_drag_does_not_seek_or_emit_playhead_changed(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    model.add_clip(
        track.id, "video", "scene", 1.0, start=3.0, asset_id="scene"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 500)
    editor.canvas.playhead_seconds = 2.0
    emitted_playhead_changes = []
    editor.canvas.playhead_changed.connect(emitted_playhead_changes.append)

    row = model.tracks.index(track)
    start_x = editor.canvas.LABEL_WIDTH + 1.0 * editor.canvas.pixels_per_second
    end_x = editor.canvas.LABEL_WIDTH + 4.5 * editor.canvas.pixels_per_second
    y = (
        editor.canvas.RULER_HEIGHT
        + row * editor.canvas.ROW_HEIGHT
        + editor.canvas.ROW_HEIGHT / 2
    )

    editor.canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress,
        start_x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    assert editor.canvas.playhead_seconds == pytest.approx(2.0)
    assert emitted_playhead_changes == []

    editor.canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove,
        end_x, y,
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
    ))
    assert editor.canvas.playhead_seconds == pytest.approx(2.0)
    assert emitted_playhead_changes == []

    editor.canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease,
        end_x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))
    assert editor.canvas.playhead_seconds == pytest.approx(2.0)
    assert emitted_playhead_changes == []
    assert editor.canvas._marquee_rect is None
    editor.close()
    editor.deleteLater()


def test_ctrl_click_adds_or_removes_an_entire_clip_group(qapp):
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "first", 1.0, asset_id="first")
    second = model.add_clip(audio.id, "audio", "second", 1.0, asset_id="second")
    other = model.add_clip(video.id, "video", "other", 1.0, start=2.0, asset_id="other")
    model.group_clips({first.id, second.id})
    editor = TimelineEditorWidget(model)

    editor.canvas._select_clip_with_modifiers(
        other, Qt.KeyboardModifier.ControlModifier
    )
    editor.canvas._select_clip_with_modifiers(
        first, Qt.KeyboardModifier.ControlModifier
    )
    assert editor.canvas.selected_clip_ids == {other.id, first.id, second.id}

    editor.canvas._select_clip_with_modifiers(
        first, Qt.KeyboardModifier.ControlModifier
    )
    assert editor.canvas.selected_clip_ids == {other.id}

    editor.close()
    editor.deleteLater()



def test_slip_edit_changes_source_in_without_moving_or_resizing_and_is_undoable(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(
        video.id, "video", "scene", 4.0, start=2.0, source_in=1.0,
        asset_id="scene",
    )
    second = model.add_clip(
        audio.id, "audio", "music", 3.0, start=7.0, source_in=0.5,
        asset_id="music",
    )
    model.group_clips({first.id, second.id})
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 700)

    rect = editor.canvas._clip_rect(first)
    assert rect is not None
    x, y = rect.center().x(), rect.center().y()
    modifiers = Qt.KeyboardModifier.AltModifier
    editor.canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, modifiers,
    ))
    editor.canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove, x + 72.0, y,
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, modifiers,
    ))
    editor.canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, x + 72.0, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, modifiers,
    ))

    assert first.source_in == pytest.approx(2.0)
    assert second.source_in == pytest.approx(1.5)
    assert first.start == pytest.approx(2.0)
    assert first.duration == pytest.approx(4.0)
    assert second.start == pytest.approx(7.0)
    assert second.duration == pytest.approx(3.0)

    editor.undo()
    assert model.get_clip(first.id).source_in == pytest.approx(1.0)
    assert model.get_clip(second.id).source_in == pytest.approx(0.5)
    editor.close()
    editor.deleteLater()


def test_slip_edit_clamps_all_selected_sources_at_zero_and_rejects_locked_tracks():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(
        video.id, "video", "first", 2.0, source_in=0.25, asset_id="first"
    )
    second = model.add_clip(
        audio.id, "audio", "second", 2.0, source_in=1.0, asset_id="second"
    )

    slipped = model.slip_clips({
        first.id: 0.0,
        second.id: 0.75,
    })
    assert slipped == [first, second]
    assert first.source_in == pytest.approx(0.0)
    assert second.source_in == pytest.approx(0.75)

    audio.locked = True
    with pytest.raises(TimelineError, match="Track is locked"):
        model.slip_clips({
            first.id: 0.5,
            second.id: 1.25,
        })
    assert first.source_in == pytest.approx(0.0)
    assert second.source_in == pytest.approx(0.75)



def test_roll_edit_drag_moves_adjacent_cut_and_is_undoable(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    left = model.add_clip(
        track.id, "video", "left", 2.0, start=1.0, source_in=0.5,
        asset_id="left",
    )
    right = model.add_clip(
        track.id, "video", "right", 2.0, start=3.0, source_in=4.0,
        asset_id="right",
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.resize(1500, 500)
    editor.roll_edit_checkbox.setChecked(True)

    rect = editor.canvas._clip_rect(left)
    assert rect is not None
    x = rect.right() - 2.0
    y = rect.center().y()
    editor.canvas.mousePressEvent(_mouse_event(
        QEvent.Type.MouseButtonPress, x, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
    ))
    assert editor.canvas._drag_mode == "roll"

    editor.canvas.mouseMoveEvent(_mouse_event(
        QEvent.Type.MouseMove, x + 36.0, y,
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
    ))
    editor.canvas.mouseReleaseEvent(_mouse_event(
        QEvent.Type.MouseButtonRelease, x + 36.0, y,
        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
    ))

    assert left.duration == pytest.approx(2.5)
    assert right.start == pytest.approx(3.5)
    assert right.duration == pytest.approx(1.5)
    assert right.source_in == pytest.approx(4.5)
    assert right.end == pytest.approx(5.0)
    assert editor.undo_button.isEnabled()

    editor.undo()
    assert model.get_clip(left.id).duration == pytest.approx(2.0)
    assert model.get_clip(right.id).start == pytest.approx(3.0)
    assert model.get_clip(right.id).duration == pytest.approx(2.0)
    assert model.get_clip(right.id).source_in == pytest.approx(4.0)

    editor.close()
    editor.deleteLater()


def test_beat_grid_snap_still_magnetically_aligns_to_clip_edges(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    reference = model.add_clip(
        track.id, "video", "reference", 1.0, start=2.1, asset_id="reference"
    )
    editor = TimelineEditorWidget(model)
    editor.canvas.set_beat_grid({
        "bpm": 120.0,
        "offset_seconds": 0.0,
        "beats_per_bar": 4,
        "snap_to_beats": True,
    })

    # 2.06s rounds to the 2.0s beat, but the nearby 2.1s clip edge
    # is inside the magnetic capture radius and should take precedence.
    assert editor.canvas._snap_time(2.06) == pytest.approx(reference.start)

    editor.close()
    editor.deleteLater()


def test_beat_grid_snap_keeps_grid_when_no_magnetic_target_is_nearby(qapp):
    model = TimelineModel.create_default(frame_rate=30.0)
    editor = TimelineEditorWidget(model)
    editor.canvas.set_beat_grid({
        "bpm": 120.0,
        "offset_seconds": 0.0,
        "beats_per_bar": 4,
        "snap_to_beats": True,
    })

    assert editor.canvas._snap_time(2.26) == pytest.approx(2.5)

    editor.close()
    editor.deleteLater()


def test_paste_clips_preserves_relative_offsets_groups_and_clip_properties():
    model = TimelineModel.create_default(frame_rate=30.0)
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(
        video.id, "video", "scene", 2.0, start=2.0, source_in=0.5,
        asset_id="scene",
    )
    first.keyframes = [{
        "property": "opacity", "time": 0.5, "value": 0.7, "interpolation": "linear",
    }]
    second = model.add_clip(
        audio.id, "audio", "music", 3.0, start=4.5, source_in=1.0,
        asset_id="music", volume=0.65, fade_in=0.2, fade_out=0.6,
    )
    model.group_clips({first.id, second.id})
    clipboard = [clip.to_dict() for clip in (first, second)]

    pasted = model.paste_clips(clipboard, 9.0)

    assert len(pasted) == 2
    copies = {clip.kind: clip for clip in pasted}
    assert copies["video"].id != first.id
    assert copies["audio"].id != second.id
    assert copies["video"].start == pytest.approx(9.0)
    assert copies["audio"].start == pytest.approx(11.5)
    assert copies["video"].source_in == pytest.approx(0.5)
    assert copies["audio"].volume == pytest.approx(0.65)
    assert copies["audio"].fade_in == pytest.approx(0.2)
    assert copies["audio"].fade_out == pytest.approx(0.6)
    assert copies["video"].keyframes == first.keyframes
    assert copies["video"].group_id == copies["audio"].group_id
    assert copies["video"].group_id != first.group_id
    assert copies["video"].auto_generated is False


def test_paste_clips_is_atomic_when_any_destination_track_is_locked():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 1.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "voice", 1.0, asset_id="voice")
    clipboard = [first.to_dict(), second.to_dict()]
    audio.locked = True
    before = model.to_dict()

    with pytest.raises(TimelineError, match="Track is locked"):
        model.paste_clips(clipboard, 5.0)

    assert model.to_dict() == before


def test_editor_cut_group_paste_and_undo_redo(qapp):
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 1.0, start=1.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "voice", 1.0, start=3.0, asset_id="voice")
    model.group_clips({first.id, second.id})
    editor = TimelineEditorWidget(model)

    editor.canvas._select_clip_with_modifiers(first, Qt.KeyboardModifier.NoModifier)
    assert editor.cut_button.isEnabled()
    editor.cut_selected()
    assert editor.model.clips == []
    assert editor.paste_button.isEnabled()

    editor.undo()
    assert len(editor.model.clips) == 2
    restored_first = editor.model.get_clip(first.id)
    assert restored_first is not None
    assert editor.canvas.selected_clip_ids == {first.id, second.id}
    assert editor.canvas.selected_clip_id == first.id
    editor.copy_selected()
    editor.canvas.playhead_seconds = 7.0
    editor.paste_selected()

    pasted = [clip for clip in editor.model.clips if clip.id not in {first.id, second.id}]
    assert len(pasted) == 2
    pasted_ids = {clip.id for clip in pasted}
    assert editor.canvas.selected_clip_ids == pasted_ids
    pasted_by_kind = {clip.kind: clip for clip in pasted}
    assert pasted_by_kind["video"].start == pytest.approx(7.0)
    assert pasted_by_kind["audio"].start == pytest.approx(9.0)
    assert pasted_by_kind["video"].group_id == pasted_by_kind["audio"].group_id
    editor.undo()
    assert len(editor.model.clips) == 2
    assert editor.canvas.selected_clip_ids == {first.id, second.id}
    editor.redo()
    assert len(editor.model.clips) == 4
    assert editor.canvas.selected_clip_ids == pasted_ids

    editor.close()
    editor.deleteLater()



def test_editor_rejects_paste_when_clipboard_asset_was_removed(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    clip = model.add_clip(track.id, "video", "scene", 1.0, asset_id="removed-scene")
    editor = TimelineEditorWidget(model)
    editor.canvas._select_clip_with_modifiers(clip, Qt.KeyboardModifier.NoModifier)
    editor.copy_selected()
    editor.canvas._set_selection(set(), None)
    editor.canvas.playhead_seconds = 5.0
    editor.set_clip_asset_validator(lambda asset_id: asset_id != "removed-scene")

    editor.paste_selected()

    assert editor.model.clips == [clip]
    assert "素材がプロジェクトから削除" in editor.status_label.text()
    editor.close()
    editor.deleteLater()


def test_editor_clears_timeline_clipboard_when_switching_projects(qapp):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    clip = model.add_clip(track.id, "video", "scene", 1.0, asset_id="scene")
    editor = TimelineEditorWidget(model)
    editor.canvas._select_clip_with_modifiers(clip, Qt.KeyboardModifier.NoModifier)

    editor.copy_selected()
    assert editor.paste_button.isEnabled()
    assert editor._clip_clipboard

    editor.set_model(TimelineModel.create_default())

    assert editor._clip_clipboard == []
    assert not editor.paste_button.isEnabled()
    editor.close()
    editor.deleteLater()

def test_model_move_clips_expands_single_requested_group_member_atomically():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 2.0, start=1.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "music", 3.0, start=4.5, asset_id="music")
    model.group_clips({first.id, second.id})

    moved = model.move_clips({first.id: (6.0, None)})

    assert {clip.id for clip in moved} == {first.id, second.id}
    assert first.start == pytest.approx(6.0)
    assert second.start == pytest.approx(9.5)
    assert first.track_id == video.id
    assert second.track_id == audio.id


def test_model_move_clips_applies_one_track_row_offset_to_all_group_members():
    model = TimelineModel.create_default()
    video_2 = model.add_track("Video 2", "video")
    video_3 = model.add_track("Video 3", "video")
    video_4 = model.add_track("Video 4", "video")
    first = model.add_clip(video_2.id, "video", "first", 1.0, start=1.0, asset_id="first")
    second = model.add_clip(video_3.id, "video", "second", 1.0, start=3.0, asset_id="second")
    model.group_clips({first.id, second.id})

    moved = model.move_clips({first.id: (4.0, video_3.id)})

    assert {clip.id for clip in moved} == {first.id, second.id}
    assert first.track_id == video_3.id
    assert second.track_id == video_4.id
    assert first.start == pytest.approx(4.0)
    assert second.start == pytest.approx(6.0)


def test_model_move_clips_rejects_conflicting_group_offsets_without_mutation():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 2.0, start=1.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "music", 3.0, start=4.0, asset_id="music")
    model.group_clips({first.id, second.id})
    before = model.to_dict()

    with pytest.raises(TimelineError, match="Grouped clips must move together"):
        model.move_clips({
            first.id: (2.0, video.id),
            second.id: (6.0, audio.id),
        })

    assert model.to_dict() == before


def test_model_move_clips_rejects_locked_group_member_without_partial_move():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 2.0, start=1.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "music", 3.0, start=4.0, asset_id="music")
    model.group_clips({first.id, second.id})
    audio.locked = True
    before = model.to_dict()

    with pytest.raises(TimelineError, match="Locked tracks cannot be moved"):
        model.move_clips({first.id: (6.0, None)})

    assert model.to_dict() == before


def test_model_move_clip_moves_all_members_of_a_group():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "scene", 1.0, start=2.0, asset_id="scene")
    second = model.add_clip(audio.id, "audio", "music", 1.0, start=7.0, asset_id="music")
    model.group_clips({first.id, second.id})

    moved = model.move_clip(first.id, 5.0, snap_seconds=None)

    assert moved is first
    assert first.start == pytest.approx(5.0)
    assert second.start == pytest.approx(10.0)

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from clip_inspector import ClipInspectorWidget
from timeline_model import TimelineClip, TimelineTrack


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    app.processEvents()


def _clip(kind: str = "audio") -> tuple[TimelineClip, TimelineTrack]:
    track_kind = "audio" if kind in {"audio", "voice"} else "overlay"
    track = TimelineTrack.create("Track 1", track_kind)
    clip = TimelineClip(
        id="clip-1",
        track_id=track.id,
        kind=kind,
        name="sample",
        start=1.0,
        duration=3.0,
        source_in=0.5,
    )
    return clip, track


def test_inspector_displays_timing_and_audio_settings(qapp):
    clip, track = _clip("audio")
    inspector = ClipInspectorWidget()
    inspector.set_selection(clip, track, None, None)

    assert inspector.title_label.text() == "sample"
    assert inspector.start_spinbox.value() == 1.0
    assert inspector.duration_spinbox.value() == 3.0
    assert inspector.source_in_spinbox.value() == 0.5
    assert not inspector.audio_group.isHidden()
    assert inspector.character_group.isHidden()

    inspector.close()
    inspector.deleteLater()


def test_inspector_emits_timing_edit_payload(qapp):
    clip, track = _clip("video")
    inspector = ClipInspectorWidget()
    inspector.set_selection(clip, track, None, None)
    edits = []
    inspector.edit_requested.connect(lambda clip_id, payload: edits.append((clip_id, payload)))

    inspector.start_spinbox.setValue(2.5)
    inspector.duration_spinbox.setValue(4.0)
    inspector.source_in_spinbox.setValue(0.75)
    inspector.apply_timing_button.click()

    assert edits == [(
        "clip-1",
        {"timing": {"start": 2.5, "duration": 4.0, "source_in": 0.75}},
    )]

    inspector.close()
    inspector.deleteLater()


def test_inspector_displays_keyframed_transform_values_at_playhead(qapp):
    clip, track = _clip("video")
    clip.position_x = 0.2
    clip.position_y = 0.3
    clip.keyframes = [
        {"property": "position_x", "time": 0.0, "value": 0.2, "interpolation": "linear"},
        {"property": "position_x", "time": 2.0, "value": 0.8, "interpolation": "linear"},
        {"property": "scale", "time": 0.0, "value": 1.0, "interpolation": "linear"},
        {"property": "scale", "time": 2.0, "value": 2.0, "interpolation": "linear"},
    ]
    inspector = ClipInspectorWidget()
    inspector.set_selection(clip, track, None, None, local_time=1.0)

    assert inspector.position_x_spinbox.value() == pytest.approx(50.0)
    assert inspector.scale_spinbox.value() == pytest.approx(150.0)
    assert not inspector.auto_position_checkbox.isChecked()
    assert not inspector.auto_position_checkbox.isEnabled()
    assert inspector.position_x_spinbox.isEnabled()

    inspector.close()
    inspector.deleteLater()


def test_inspector_disables_editing_for_locked_or_multi_selection(qapp):
    clip, track = _clip("character")
    inspector = ClipInspectorWidget()
    inspector.set_selection(clip, track, None, None)
    assert inspector.apply_character_button.isEnabled()

    track.locked = True
    inspector.set_selection(clip, track, None, None)
    assert not inspector.apply_timing_button.isEnabled()
    assert not inspector.apply_character_button.isEnabled()

    track.locked = False
    inspector.set_selection(clip, track, None, None, selection_count=2)
    assert inspector._clip_id is None
    assert not inspector.apply_timing_button.isEnabled()

    inspector.close()
    inspector.deleteLater()


def test_inspector_shows_transform_controls_for_video_and_image(qapp):
    for kind in ("video", "image"):
        clip, track = _clip(kind)
        inspector = ClipInspectorWidget()
        inspector.set_selection(clip, track, None, None)

        assert not inspector.character_group.isHidden()
        assert inspector.apply_character_button.isEnabled()

        inspector.close()
        inspector.deleteLater()


def test_inspector_emits_character_transform_payload(qapp):
    clip, track = _clip("character")
    inspector = ClipInspectorWidget()
    inspector.set_selection(clip, track, None, None)
    edits = []
    inspector.edit_requested.connect(lambda clip_id, payload: edits.append((clip_id, payload)))

    inspector.auto_position_checkbox.setChecked(False)
    inspector.position_x_spinbox.setValue(25.0)
    inspector.position_y_spinbox.setValue(70.0)
    inspector.scale_spinbox.setValue(135.0)
    inspector.rotation_spinbox.setValue(-22.5)
    inspector.opacity_spinbox.setValue(65.0)
    inspector.apply_character_button.click()

    assert edits[0][0] == "clip-1"
    assert edits[0][1]["character"] == {
        "position_x": 0.25,
        "position_y": 0.7,
        "scale": 1.35,
        "rotation_deg": -22.5,
        "opacity": 0.65,
    }

    inspector.close()
    inspector.deleteLater()


def test_inspector_emits_audio_gain_and_fade_settings(qapp):
    clip, track = _clip("audio")
    inspector = ClipInspectorWidget()
    inspector.set_selection(clip, track, None, None)
    edits = []
    inspector.edit_requested.connect(lambda clip_id, payload: edits.append((clip_id, payload)))

    inspector.volume_spinbox.setValue(65.0)
    inspector.fade_in_spinbox.setValue(0.5)
    inspector.fade_out_spinbox.setValue(0.75)
    inspector.apply_audio_button.click()

    assert edits == [(
        "clip-1",
        {"audio": {"volume": 0.65, "fade_in": 0.5, "fade_out": 0.75}},
    )]

    inspector.close()
    inspector.deleteLater()



def test_motion_inspector_lists_and_edits_selected_lip_sync_key(qapp):
    clip, track = _clip("motion")
    track.kind = "motion"
    frames = [
        {"time": 0.0, "mouth_openness": 0.1, "vowels": {"A": 0.1}},
        {"time": 0.5, "mouth_openness": 0.8, "vowels": {"A": 0.6}},
    ]
    inspector = ClipInspectorWidget()
    inspector.set_selection(
        clip, track, None, "take.motion.json",
        motion_keyframes=frames, motion_time=0.5,
    )
    assert not inspector.motion_group.isHidden()
    assert inspector.motion_points_list.count() == 2
    assert inspector.motion_time_spinbox.value() == pytest.approx(0.5)

    inspector.motion_points_list.setCurrentRow(1)
    assert inspector.motion_time_spinbox.value() == pytest.approx(0.5)
    inspector.motion_time_spinbox.setValue(0.75)
    inspector.motion_value_spinbox.setValue(0.95)
    edits = []
    inspector.edit_requested.connect(
        lambda clip_id, payload: edits.append((clip_id, payload))
    )
    inspector.motion_upsert_button.click()

    assert edits == [(
        "clip-1",
        {
            "motion_keyframe": {
                "action": "upsert",
                "channel": "mouth_openness",
                "source_time": 0.5,
                "time": 0.75,
                "value": 0.95,
            }
        },
    )]
    inspector.close()
    inspector.deleteLater()


def test_motion_inspector_disables_edits_for_locked_tracks(qapp):
    clip, track = _clip("motion")
    track.kind = "motion"
    track.locked = True
    inspector = ClipInspectorWidget()
    inspector.set_selection(
        clip, track, None, "take.motion.json",
        motion_keyframes=[{"time": 0.0, "mouth_openness": 0.5}],
    )

    assert not inspector.motion_upsert_button.isEnabled()
    assert not inspector.motion_time_spinbox.isEnabled()
    assert inspector.motion_points_list.isEnabled()
    inspector.close()
    inspector.deleteLater()

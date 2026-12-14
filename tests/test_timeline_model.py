from __future__ import annotations

import pytest

from timeline_model import TimelineError, TimelineModel


def _model_with_clip():
    model = TimelineModel.create_default()
    video_track = next(track for track in model.tracks if track.kind == "video")
    clip = model.add_clip(
        video_track.id,
        "video",
        "scene.mov",
        12.0,
        start=2.0,
        source_in=1.5,
        asset_id="asset-video",
    )
    return model, video_track, clip


def test_timeline_round_trip_preserves_tracks_clips_and_frame_rate():
    model, _, clip = _model_with_clip()
    model.frame_rate = 29.97

    restored = TimelineModel.from_dict(model.to_dict())

    assert restored.frame_rate == 29.97
    assert len(restored.tracks) == 4
    restored_clip = restored.get_clip(clip.id)
    assert restored_clip is not None
    assert restored_clip.start == 2.0
    assert restored_clip.source_in == 1.5
    assert restored_clip.duration == 12.0
    assert restored_clip.asset_id == "asset-video"


def test_move_clip_snaps_to_grid_and_can_move_between_compatible_tracks():
    model, _, clip = _model_with_clip()
    second_video_track = model.add_track("Video 2", "video")

    moved = model.move_clip(clip.id, 4.24, track_id=second_video_track.id)

    assert moved.start == 4.2
    assert moved.track_id == second_video_track.id


def test_clip_cannot_move_to_incompatible_track():
    model, _, clip = _model_with_clip()
    audio_track = next(track for track in model.tracks if track.kind == "audio")

    with pytest.raises(TimelineError, match="different kind"):
        model.move_clip(clip.id, 5.0, track_id=audio_track.id)


def test_trim_changes_source_in_and_duration_without_changing_timeline_start():
    model, _, clip = _model_with_clip()

    trimmed = model.trim_clip(clip.id, source_in=3.0, duration=6.5)

    assert trimmed.start == 2.0
    assert trimmed.source_in == 3.0
    assert trimmed.duration == 6.5
    assert trimmed.source_out == 9.5


def test_split_creates_two_non_overlapping_source_contiguous_clips():
    model, _, clip = _model_with_clip()

    left, right = model.split_clip(clip.id, 8.0)

    assert left.id == clip.id
    assert left.start == 2.0
    assert left.duration == 6.0
    assert right.start == 8.0
    assert right.duration == 6.0
    assert right.source_in == 7.5
    assert left.source_out == right.source_in
    assert len(model.clips) == 2


def test_split_too_close_to_edges_is_rejected():
    model, _, clip = _model_with_clip()

    with pytest.raises(TimelineError, match="Split point"):
        model.split_clip(clip.id, clip.start + 0.01)

    with pytest.raises(TimelineError, match="Split point"):
        model.split_clip(clip.id, clip.end - 0.01)


def test_remove_track_requires_explicit_clip_removal():
    model, track, clip = _model_with_clip()

    with pytest.raises(TimelineError, match="still contains clips"):
        model.remove_track(track.id)

    assert model.get_clip(clip.id) is not None
    assert model.remove_track(track.id, remove_clips=True)
    assert model.get_clip(clip.id) is None


def test_clip_timing_and_track_references_are_validated_on_load():
    model, _, _ = _model_with_clip()
    payload = model.to_dict()
    payload["clips"][0]["start"] = -1

    with pytest.raises(TimelineError, match="cannot be negative"):
        TimelineModel.from_dict(payload)

    payload = model.to_dict()
    payload["clips"][0]["track_id"] = "missing-track"
    with pytest.raises(TimelineError, match="unknown track"):
        TimelineModel.from_dict(payload)


def test_timeline_duration_is_maximum_clip_end_not_sum_of_clip_durations():
    model, track, _ = _model_with_clip()
    model.add_clip(track.id, "video", "later.mov", 3.0, start=20.0, asset_id="later")

    assert model.duration_sec == 23.0


def test_project_document_persists_timeline_payload(tmp_path):
    from project_model import ProjectDocument

    project = ProjectDocument.create("Timeline Project")
    timeline = TimelineModel.create_default()
    track = next(item for item in timeline.tracks if item.kind == "audio")
    clip = timeline.add_clip(
        track.id,
        "audio",
        "music.wav",
        18.0,
        start=3.0,
        asset_id="asset-audio",
    )
    project.timeline = timeline.to_dict()

    saved_path = project.save(tmp_path / "timeline.auralproj")
    restored_project = ProjectDocument.load(saved_path)
    restored_timeline = TimelineModel.from_dict(restored_project.timeline)

    restored_clip = restored_timeline.get_clip(clip.id)
    assert restored_clip is not None
    assert restored_clip.start == 3.0
    assert restored_clip.duration == 18.0
    assert restored_clip.asset_id == "asset-audio"


def test_clip_converts_between_timeline_and_source_positions_with_clamping():
    model, _, clip = _model_with_clip()

    assert clip.source_time_at(2.0) == 1.5
    assert clip.source_time_at(5.0) == 4.5
    assert clip.source_time_at(0.0) == 1.5
    assert clip.source_time_at(99.0) == 13.5
    assert clip.timeline_time_at(1.5) == 2.0
    assert clip.timeline_time_at(4.5) == 5.0
    assert clip.timeline_time_at(0.0) == 2.0
    assert clip.timeline_time_at(999.0) == clip.end


def test_next_clip_after_returns_next_enabled_clip_on_same_track_across_gap():
    model, track, current = _model_with_clip()
    disabled = model.add_clip(
        track.id, "video", "disabled.mov", 2.0, start=current.end, asset_id="disabled"
    )
    disabled.enabled = False
    overlapping = model.add_clip(
        track.id, "video", "overlap.mov", 2.0, start=current.end - 0.5, asset_id="overlap"
    )
    later_track = model.add_track("Video 2", "video")
    model.add_clip(
        later_track.id, "video", "other-track.mov", 2.0, start=current.end, asset_id="other"
    )
    next_clip = model.add_clip(
        track.id, "video", "next.mov", 2.0, start=current.end + 1.25, asset_id="next"
    )

    assert model.next_clip_after(current.id) is next_clip
    assert model.next_clip_after(disabled.id) is None
    assert model.next_clip_after(overlapping.id) is None


def test_next_clip_after_returns_none_for_unknown_or_final_clip():
    model, _, clip = _model_with_clip()

    assert model.next_clip_after("missing") is None
    assert model.next_clip_after(clip.id) is None


def test_upsert_voice_clip_preserves_user_moved_and_trimmed_existing_clip():
    model = TimelineModel.create_default()
    voice_track = next(track for track in model.tracks if track.kind == "audio")
    alternate_track = model.add_track("Dialogue", "audio")
    existing = model.add_clip(
        voice_track.id,
        "voice",
        "Narrator: original",
        4.0,
        start=12.5,
        source_in=0.75,
        asset_id="old-voice",
        script_line_id="line-voice-1",
    )
    model.move_clip(existing.id, 12.5, track_id=alternate_track.id, snap_seconds=None)
    model.trim_clip(existing.id, source_in=1.25, duration=2.5)

    restored, changed = model.upsert_voice_clip(
        voice_track.id,
        "Narrator: regenerated",
        3.0,
        start=0.0,
        asset_id="new-voice",
        script_line_id="line-voice-1",
    )

    assert restored is existing
    assert changed
    assert existing.track_id == alternate_track.id
    assert existing.name == "Narrator: original"
    assert existing.start == 12.5
    assert existing.duration == 2.5
    assert existing.source_in == 1.25
    assert existing.asset_id == "new-voice"
    assert len([clip for clip in model.clips if clip.script_line_id == "line-voice-1"]) == 1


def test_upsert_voice_clip_creates_missing_line_at_script_position():
    model = TimelineModel.create_default()
    voice_track = next(track for track in model.tracks if track.kind == "audio")

    created, changed = model.upsert_voice_clip(
        voice_track.id,
        "Narrator: first line",
        1.75,
        start=3.25,
        asset_id="voice-asset",
        script_line_id="line-new",
    )

    assert changed
    assert created.kind == "voice"
    assert created.track_id == voice_track.id
    assert created.start == 3.25
    assert created.duration == 1.75
    assert created.source_in == 0.0
    assert created.asset_id == "voice-asset"
    assert created.script_line_id == "line-new"


def test_upsert_generated_voice_refreshes_timing_until_the_user_edits_it():
    model = TimelineModel.create_default()
    voice_track = next(track for track in model.tracks if track.kind == "audio")

    created, _changed = model.upsert_voice_clip(
        voice_track.id,
        "Narrator: first line",
        1.0,
        start=0.0,
        asset_id="voice-v1",
        script_line_id="line-generated",
    )
    assert created.auto_generated

    updated, changed = model.upsert_voice_clip(
        voice_track.id,
        "Narrator: regenerated line",
        1.6,
        start=0.4,
        asset_id="voice-v2",
        script_line_id="line-generated",
    )
    assert changed
    assert updated is created
    assert updated.name == "Narrator: regenerated line"
    assert updated.start == 0.4
    assert updated.duration == 1.6
    assert updated.asset_id == "voice-v2"

    alternate = model.add_track("Dialogue edit", "audio")
    model.move_clip(created.id, 8.0, track_id=alternate.id, snap_seconds=None)
    model.trim_clip(created.id, duration=0.5)

    preserved, changed_after_edit = model.upsert_voice_clip(
        voice_track.id,
        "Narrator: latest",
        2.1,
        start=0.0,
        asset_id="voice-v3",
        script_line_id="line-generated",
    )
    assert changed_after_edit  # the source WAV changes, but the user's edit remains
    assert preserved.track_id == alternate.id
    assert preserved.start == 8.0
    assert preserved.duration == 0.5
    assert preserved.name == "Narrator: regenerated line"
    assert preserved.asset_id == "voice-v3"



def test_legacy_audio_clip_payload_defaults_to_full_volume_without_fades():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(track.id, "audio", "legacy.wav", 2.0, asset_id="legacy")
    payload = model.to_dict()
    for key in ("volume", "fade_in", "fade_out"):
        payload["clips"][0].pop(key)

    restored = TimelineModel.from_dict(payload).get_clip(clip.id)

    assert restored is not None
    assert restored.volume == 1.0
    assert restored.fade_in == 0.0
    assert restored.fade_out == 0.0


def test_audio_clip_volume_and_fades_round_trip_and_can_be_updated():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id,
        "voice",
        "narration.wav",
        5.0,
        asset_id="voice",
        volume=0.65,
        fade_in=0.4,
        fade_out=1.2,
    )

    restored = TimelineModel.from_dict(model.to_dict()).get_clip(clip.id)
    assert restored is not None
    assert restored.volume == 0.65
    assert restored.fade_in == 0.4
    assert restored.fade_out == 1.2

    model.set_audio_properties(clip.id, volume=0.3, fade_in=0.8, fade_out=0.5)
    assert clip.volume == 0.3
    assert clip.fade_in == 0.8
    assert clip.fade_out == 0.5


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"volume": -0.1}, "between 0 and 1"),
        ({"volume": 1.1}, "between 0 and 1"),
        ({"fade_in": -0.1}, "cannot be negative"),
        ({"fade_out": 2.1}, "cannot exceed clip duration"),
    ],
)
def test_audio_clip_properties_reject_invalid_values(settings, message):
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(track.id, "audio", "music.wav", 2.0, asset_id="music")

    with pytest.raises(TimelineError, match=message):
        model.set_audio_properties(clip.id, **settings)


def test_trimming_audio_clip_clamps_fades_to_new_clip_duration():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id, "audio", "music.wav", 5.0, asset_id="music",
        fade_in=4.0, fade_out=3.0,
    )

    model.trim_clip(clip.id, duration=1.5)

    assert clip.duration == 1.5
    assert clip.fade_in == 1.5
    assert clip.fade_out == 1.5


def test_split_audio_clip_keeps_fades_on_outer_edges_and_volume_on_both_parts():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id, "audio", "music.wav", 8.0, asset_id="music",
        volume=0.7, fade_in=1.0, fade_out=2.0,
    )

    left, right = model.split_clip(clip.id, 4.0)

    assert left.fade_in == 1.0
    assert left.fade_out == 0.0
    assert right.fade_in == 0.0
    assert right.fade_out == 2.0
    assert left.volume == right.volume == 0.7



def test_character_transform_round_trips_and_survives_splitting():
    model = TimelineModel.create_default()
    overlay = next(track for track in model.tracks if track.kind == "overlay")
    clip = model.add_clip(
        overlay.id, "character", "actor", 4.0, asset_id="actor.vrm",
    )
    model.set_character_transform(
        clip.id, position_x=0.25, position_y=0.7, scale=1.35, rotation_deg=-22.5
    )

    restored = TimelineModel.from_dict(model.to_dict()).get_clip(clip.id)
    assert restored is not None
    assert restored.position_x == pytest.approx(0.25)
    assert restored.position_y == pytest.approx(0.7)
    assert restored.scale == pytest.approx(1.35)
    assert restored.rotation_deg == pytest.approx(-22.5)

    left, right = model.split_clip(clip.id, 2.0)
    assert left.position_x == right.position_x == pytest.approx(0.25)
    assert left.position_y == right.position_y == pytest.approx(0.7)
    assert left.scale == right.scale == pytest.approx(1.35)
    assert left.rotation_deg == right.rotation_deg == pytest.approx(-22.5)


def test_legacy_character_clip_defaults_to_automatic_stage_transform():
    model = TimelineModel.create_default()
    overlay = next(track for track in model.tracks if track.kind == "overlay")
    clip = model.add_clip(overlay.id, "character", "legacy actor", 1.0, asset_id="actor.vrm")
    payload = model.to_dict()
    for key in ("position_x", "position_y", "scale", "rotation_deg"):
        payload["clips"][0].pop(key)

    restored = TimelineModel.from_dict(payload).get_clip(clip.id)
    assert restored is not None
    assert restored.position_x is None
    assert restored.position_y is None
    assert restored.scale == 1.0
    assert restored.rotation_deg == 0.0


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"position_x": 0.2, "position_y": None}, "both be set or both be automatic"),
        ({"position_x": -0.01, "position_y": 0.5}, "position_x must be between"),
        ({"position_x": 0.5, "position_y": 1.01}, "position_y must be between"),
        ({"scale": 0.05}, "scale must be between"),
        ({"scale": 2.6}, "scale must be between"),
        ({"rotation_deg": 181.0}, "rotation_deg must be between"),
    ],
)
def test_character_transform_rejects_invalid_values(settings, message):
    model = TimelineModel.create_default()
    overlay = next(track for track in model.tracks if track.kind == "overlay")
    clip = model.add_clip(overlay.id, "character", "actor", 1.0, asset_id="actor.vrm")

    with pytest.raises(TimelineError, match=message):
        model.set_character_transform(clip.id, **settings)


def test_character_transform_cannot_be_applied_to_non_character_clip():
    model = TimelineModel.create_default()
    video_track = next(track for track in model.tracks if track.kind == "video")
    clip = model.add_clip(video_track.id, "video", "scene", 1.0, asset_id="scene.mp4")

    with pytest.raises(TimelineError, match="require a character clip"):
        model.set_character_transform(
            clip.id, position_x=0.5, position_y=0.5, scale=1.0, rotation_deg=0.0
        )



def test_ripple_delete_closes_selected_time_ranges_per_track():
    model = TimelineModel.create_default()
    video = next(track for track in model.tracks if track.kind == "video")
    audio = next(track for track in model.tracks if track.kind == "audio")
    first = model.add_clip(video.id, "video", "first", 2.0, start=0.0, asset_id="v1")
    second = model.add_clip(video.id, "video", "second", 1.0, start=4.0, asset_id="v2")
    third = model.add_clip(video.id, "video", "third", 2.0, start=7.0, asset_id="v3")
    audio_clip = model.add_clip(audio.id, "audio", "music", 4.0, start=7.0, asset_id="a1")

    removed = model.ripple_delete_clips({first.id, second.id})

    assert set(removed) == {first.id, second.id}
    assert model.get_clip(first.id) is None
    assert model.get_clip(second.id) is None
    assert model.get_clip(third.id).start == pytest.approx(4.0)
    assert model.get_clip(audio_clip.id).start == pytest.approx(7.0)
    model._validate()


def test_ripple_delete_merges_overlapping_ranges_without_double_shifting():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    first = model.add_clip(track.id, "video", "first", 2.0, start=1.0, asset_id="a")
    second = model.add_clip(track.id, "video", "second", 2.0, start=2.0, asset_id="b")
    following = model.add_clip(track.id, "video", "following", 1.0, start=6.0, asset_id="next")

    model.ripple_delete_clips({first.id, second.id})

    assert model.get_clip(following.id).start == pytest.approx(3.0)


def test_ripple_delete_rejects_locked_tracks_without_mutating_timeline():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "video")
    track.locked = True
    first = model.add_clip(track.id, "video", "locked", 1.0, asset_id="locked")
    following = model.add_clip(track.id, "video", "following", 1.0, start=2.0, asset_id="following")

    with pytest.raises(TimelineError, match="locked"):
        model.ripple_delete_clips({first.id})

    assert model.get_clip(first.id) is not None
    assert model.get_clip(following.id).start == pytest.approx(2.0)



def test_roll_edit_moves_shared_cut_and_preserves_sequence_and_source_out():
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    left = model.add_clip(
        track.id, "video", "left", 2.0, start=1.0, source_in=1.0,
        asset_id="left",
    )
    right = model.add_clip(
        track.id, "video", "right", 2.0, start=3.0, source_in=5.0,
        asset_id="right",
    )
    original_sequence_end = right.end
    original_source_out = right.source_out

    model.roll_edit(left.id, right.id, 0.5)

    assert left.duration == pytest.approx(2.5)
    assert right.start == pytest.approx(3.5)
    assert right.duration == pytest.approx(1.5)
    assert right.source_in == pytest.approx(5.5)
    assert right.source_out == pytest.approx(original_source_out)
    assert right.end == pytest.approx(original_sequence_end)

    model.roll_edit(left.id, right.id, -0.75)
    assert left.duration == pytest.approx(1.75)
    assert right.start == pytest.approx(2.75)
    assert right.duration == pytest.approx(2.25)
    assert right.source_in == pytest.approx(4.75)
    assert right.source_out == pytest.approx(original_source_out)


def test_roll_edit_rejects_non_adjacent_locked_and_too_short_edits_atomically():
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "video")
    left = model.add_clip(track.id, "video", "left", 1.0, start=1.0, asset_id="left")
    right = model.add_clip(track.id, "video", "right", 1.0, start=2.0, asset_id="right")
    before = (left.duration, right.start, right.duration, right.source_in)

    with pytest.raises(TimelineError, match="too short"):
        model.roll_edit(left.id, right.id, 0.96)
    assert (left.duration, right.start, right.duration, right.source_in) == before

    right.start = 2.2
    with pytest.raises(TimelineError, match="adjacent"):
        model.roll_edit(left.id, right.id, 0.1)
    assert (left.duration, right.start, right.duration, right.source_in) == (
        before[0], 2.2, before[2], before[3]
    )

    right.start = 2.0
    track.locked = True
    with pytest.raises(TimelineError, match="locked"):
        model.roll_edit(left.id, right.id, 0.1)
    assert (left.duration, right.start, right.duration, right.source_in) == before

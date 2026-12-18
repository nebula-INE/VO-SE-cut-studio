from __future__ import annotations

import pytest

from lipsync import LipSyncFrame
from timeline_lipsync import bake_voice_clip_motion_keyframes, timeline_lipsync_state
from timeline_model import TimelineModel


def _model_with_character_and_voice():
    model = TimelineModel.create_default()
    overlay = next(track for track in model.tracks if track.kind == "overlay")
    audio = next(track for track in model.tracks if track.kind == "audio")
    model.add_clip(
        overlay.id, "character", "actor", 3.0, start=1.0,
        script_line_id="__aural_builtin_2d_character__",
    )
    voice = model.add_clip(
        audio.id, "voice", "voice.wav", 2.0, start=1.0,
        source_in=0.0, asset_id="voice",
    )
    frames = [
        LipSyncFrame(0.0, 0.0),
        LipSyncFrame(0.5, 0.8, {"A": 0.6, "I": 0.2}),
        LipSyncFrame(1.0, 0.4, {"O": 0.4}),
    ]
    return model, voice, frames


def test_timeline_lipsync_uses_voice_source_time_and_active_character():
    model, voice, frames = _model_with_character_and_voice()
    state = timeline_lipsync_state(model, 1.5, {voice.id: frames})
    assert state is not None
    assert state["mouth_openness"] == 0.8
    assert state["vowels"] == {"A": 0.6, "I": 0.2}

    voice.source_in = 0.5
    offset_state = timeline_lipsync_state(model, 1.5, {voice.id: frames})
    assert offset_state == {"mouth_openness": 0.4, "vowels": {"O": 0.4}}


def test_timeline_lipsync_respects_fades_and_track_mute():
    model, voice, frames = _model_with_character_and_voice()
    voice.fade_in = 1.0
    faded = timeline_lipsync_state(model, 1.5, {voice.id: frames})
    assert faded is not None
    assert faded["mouth_openness"] == 0.4
    assert faded["vowels"] == {"A": 0.3, "I": 0.1}

    model.get_track(voice.track_id).muted = True
    muted = timeline_lipsync_state(model, 1.5, {voice.id: frames})
    assert muted == {"mouth_openness": 0.0, "vowels": {}}


def test_timeline_lipsync_closes_when_voice_is_inactive_and_clears_outside_character():
    model, voice, frames = _model_with_character_and_voice()
    assert timeline_lipsync_state(model, 0.99, {voice.id: frames}) is None
    assert timeline_lipsync_state(model, 4.0, {voice.id: frames}) is None
    voice.enabled = False
    assert timeline_lipsync_state(model, 1.5, {voice.id: frames}) == {
        "mouth_openness": 0.0, "vowels": {}
    }


def test_multiple_character_tracks_receive_voice_from_the_matching_audio_track():
    model, first_voice, frames = _model_with_character_and_voice()
    first_character_track = model.get_track(
        next(clip.track_id for clip in model.clips if clip.kind == "character")
    )
    second_character_track = model.add_track("Overlay 2", "overlay")
    second_audio_track = model.add_track("Voice 2", "audio")
    model.add_clip(
        second_character_track.id,
        "character",
        "actor two",
        3.0,
        start=1.0,
        asset_id="actor-two.vrm",
    )
    second_voice = model.add_clip(
        second_audio_track.id,
        "voice",
        "voice two.wav",
        2.0,
        start=1.0,
        asset_id="voice-two",
    )
    second_frames = [
        LipSyncFrame(0.0, 0.0),
        LipSyncFrame(0.5, 0.9, {"O": 0.9}),
    ]

    first = timeline_lipsync_state(
        model,
        1.5,
        {first_voice.id: frames, second_voice.id: second_frames},
        character_track_id=first_character_track.id,
    )
    second = timeline_lipsync_state(
        model,
        1.5,
        {first_voice.id: frames, second_voice.id: second_frames},
        character_track_id=second_character_track.id,
    )

    assert first == {"mouth_openness": 0.8, "vowels": {"A": 0.6, "I": 0.2}}
    assert second == {"mouth_openness": 0.9, "vowels": {"O": 0.9}}


def test_one_voice_track_remains_shared_by_multiple_character_tracks():
    model, voice, frames = _model_with_character_and_voice()
    second_character_track = model.add_track("Overlay 2", "overlay")
    model.add_clip(
        second_character_track.id,
        "character",
        "actor two",
        3.0,
        start=1.0,
        asset_id="actor-two.vrm",
    )

    second = timeline_lipsync_state(
        model,
        1.5,
        {voice.id: frames},
        character_track_id=second_character_track.id,
    )

    assert second == {"mouth_openness": 0.8, "vowels": {"A": 0.6, "I": 0.2}}


def test_character_without_a_paired_voice_track_stays_silent():
    model, first_voice, frames = _model_with_character_and_voice()
    second_character_track = model.add_track("Overlay 2", "overlay")
    third_character_track = model.add_track("Overlay 3", "overlay")
    second_audio_track = model.add_track("Voice 2", "audio")
    model.add_clip(
        second_character_track.id, "character", "actor two", 3.0,
        start=1.0, asset_id="actor-two.vrm",
    )
    model.add_clip(
        third_character_track.id, "character", "actor three", 3.0,
        start=1.0, asset_id="actor-three.vrm",
    )
    second_voice = model.add_clip(
        second_audio_track.id, "voice", "voice two.wav", 2.0,
        start=1.0, asset_id="voice-two",
    )

    third = timeline_lipsync_state(
        model,
        1.5,
        {
            first_voice.id: frames,
            second_voice.id: [LipSyncFrame(0.0, 0.0), LipSyncFrame(0.5, 1.0, {"A": 1.0})],
        },
        character_track_id=third_character_track.id,
    )

    assert third == {"mouth_openness": 0.0, "vowels": {}}


def test_muting_first_voice_track_does_not_shift_second_character_to_it():
    model, first_voice, frames = _model_with_character_and_voice()
    first_character_track = model.get_track(
        next(clip.track_id for clip in model.clips if clip.kind == "character")
    )
    second_character_track = model.add_track("Overlay 2", "overlay")
    second_audio_track = model.add_track("Voice 2", "audio")
    first_character_track.visible = False
    model.get_track(first_voice.track_id).muted = True
    model.add_clip(
        second_character_track.id, "character", "actor two", 3.0,
        start=1.0, asset_id="actor-two.vrm",
    )
    second_voice = model.add_clip(
        second_audio_track.id, "voice", "voice two.wav", 2.0,
        start=1.0, asset_id="voice-two",
    )
    second_frames = [LipSyncFrame(0.0, 0.0), LipSyncFrame(0.5, 0.9, {"O": 0.9})]

    second = timeline_lipsync_state(
        model,
        1.5,
        {first_voice.id: frames, second_voice.id: second_frames},
        character_track_id=second_character_track.id,
    )

    assert second == {"mouth_openness": 0.9, "vowels": {"O": 0.9}}



def test_bake_voice_clip_motion_keyframes_preserves_source_offset_and_fades():
    model, voice, _frames = _model_with_character_and_voice()
    voice.duration = 1.0
    voice.source_in = 0.5
    voice.volume = 0.8
    voice.fade_in = 0.5
    voice.fade_out = 0.5
    frames = [
        LipSyncFrame(0.0, 0.1, {"A": 0.1}),
        LipSyncFrame(0.5, 0.6, {"A": 0.4, "I": 0.2}),
        LipSyncFrame(1.0, 1.0, {"O": 0.9}),
        LipSyncFrame(1.5, 0.7, {"E": 0.5}),
    ]

    keyframes = bake_voice_clip_motion_keyframes(
        model, voice, frames, fps=10.0
    )

    assert keyframes[0]["time"] == pytest.approx(0.0)
    assert keyframes[0]["mouth_openness"] == pytest.approx(0.0)
    midpoint = next(item for item in keyframes if item["time"] == pytest.approx(0.5))
    assert midpoint["mouth_openness"] == pytest.approx(0.8)
    assert midpoint["vowels"] == {"O": pytest.approx(0.72)}
    assert keyframes[-1]["time"] == pytest.approx(voice.duration)
    assert keyframes[-1]["mouth_openness"] == pytest.approx(0.0)


def test_bake_voice_clip_motion_keyframes_rejects_non_voice_and_empty_analysis():
    model, voice, frames = _model_with_character_and_voice()
    video_track = next(track for track in model.tracks if track.kind == "overlay")
    character = next(clip for clip in model.clips if clip.kind == "character")

    with pytest.raises(ValueError, match="Voice"):
        bake_voice_clip_motion_keyframes(model, character, frames)
    with pytest.raises(ValueError, match="解析"):
        bake_voice_clip_motion_keyframes(model, voice, [])

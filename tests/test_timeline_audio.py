from __future__ import annotations

import pytest

from timeline_audio import active_audio_clips, clip_volume_at
from timeline_model import TimelineModel


def test_audio_schedule_returns_concurrent_enabled_clips():
    model = TimelineModel.create_default()
    audio_track = next(track for track in model.tracks if track.kind == "audio")
    second_track = model.add_track("Audio 2", "audio")
    first = model.add_clip(
        audio_track.id, "audio", "music.wav", 8.0,
        start=1.0, source_in=2.0, asset_id="music",
    )
    second = model.add_clip(
        second_track.id, "audio", "voice.wav", 3.0,
        start=4.0, source_in=0.5, asset_id="voice",
    )

    active = active_audio_clips(model, 4.5)

    assert [clip.id for clip, _track in active] == [first.id, second.id]
    assert first.source_time_at(4.5) == 5.5
    assert second.source_time_at(4.5) == 1.0


def test_audio_schedule_respects_clip_boundaries_and_track_mute():
    model = TimelineModel.create_default()
    track = next(track for track in model.tracks if track.kind == "audio")
    clip = model.add_clip(
        track.id, "audio", "music.wav", 2.0,
        start=3.0, asset_id="music",
    )

    assert active_audio_clips(model, 2.99) == []
    assert active_audio_clips(model, 3.0) == [(clip, track)]
    assert active_audio_clips(model, 5.0) == []

    track.muted = True
    assert active_audio_clips(model, 4.0) == []


def test_audio_schedule_ignores_disabled_and_non_audio_clips():
    model = TimelineModel.create_default()
    audio_track = next(track for track in model.tracks if track.kind == "audio")
    video_track = next(track for track in model.tracks if track.kind == "video")
    disabled = model.add_clip(
        audio_track.id, "audio", "disabled.wav", 5.0, asset_id="disabled"
    )
    disabled.enabled = False
    model.add_clip(
        video_track.id, "video", "video.mp4", 5.0, asset_id="video"
    )

    assert active_audio_clips(model, 1.0) == []


def test_voice_clips_are_scheduled_as_audio():
    model = TimelineModel.create_default()
    audio_track = next(track for track in model.tracks if track.kind == "audio")
    voice = model.add_clip(
        audio_track.id, "voice", "narration.wav", 1.5, asset_id="voice"
    )

    assert active_audio_clips(model, 0.5) == [(voice, audio_track)]



def test_clip_volume_at_applies_clip_gain_and_linear_edge_fades():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id,
        "audio",
        "music.wav",
        4.0,
        start=2.0,
        asset_id="music",
        volume=0.8,
        fade_in=1.0,
        fade_out=2.0,
    )

    assert clip_volume_at(clip, 2.0) == 0.0
    assert clip_volume_at(clip, 2.5) == 0.4
    assert clip_volume_at(clip, 3.0) == 0.8
    assert clip_volume_at(clip, 5.0) == 0.4
    assert clip_volume_at(clip, 6.0) == 0.0


def test_clip_volume_at_without_fades_returns_configured_gain():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id, "voice", "voice.wav", 3.0, asset_id="voice", volume=0.35
    )

    assert clip_volume_at(clip, 1.5) == 0.35



def test_live_preview_gain_uses_volume_keyframes_before_fades():
    model = TimelineModel.create_default()
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(
        track.id, "audio", "automation", 4.0, start=2.0,
        asset_id="automation", fade_in=2.0,
    )
    model.set_keyframe(clip.id, 0.0, 0.8)
    model.set_keyframe(clip.id, 4.0, 0.4)

    assert clip_volume_at(clip, 2.0) == pytest.approx(0.0)
    assert clip_volume_at(clip, 3.0) == pytest.approx(0.35)
    assert clip_volume_at(clip, 4.0) == pytest.approx(0.6)

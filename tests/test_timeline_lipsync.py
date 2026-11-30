from __future__ import annotations

from lipsync import LipSyncFrame
from timeline_lipsync import timeline_lipsync_state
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

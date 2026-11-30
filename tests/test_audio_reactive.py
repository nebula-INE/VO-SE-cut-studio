from __future__ import annotations

import wave

import numpy as np
import pytest

from audio_reactive import (
    AudioReactiveError,
    analyze_audio_file,
    audio_reactive_preset_config,
    build_reactive_filter,
    feature_expression,
)


def _write_stereo_tone(path, frequency: float | None, *, duration: float = 3.0):
    sample_rate = 48_000
    count = int(sample_rate * duration)
    if frequency is None:
        mono = np.zeros(count, dtype=np.float32)
    else:
        time_axis = np.arange(count, dtype=np.float32) / sample_rate
        mono = 0.55 * np.sin(2.0 * np.pi * frequency * time_axis)
    stereo = np.column_stack((mono, mono))
    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm.tobytes())


def test_audio_reactive_analysis_detects_low_and_voice_frequency_bands(tmp_path):
    bass_path = tmp_path / "bass.wav"
    voice_path = tmp_path / "voice.wav"
    _write_stereo_tone(bass_path, 80.0)
    _write_stereo_tone(voice_path, 1000.0)

    bass = analyze_audio_file(bass_path, frame_rate=30.0)
    voice = analyze_audio_file(voice_path, frame_rate=30.0)

    assert bass.frame_rate == 30.0
    assert bass.duration_seconds == pytest.approx(3.0)
    assert len(bass.frames) == 90
    assert max(frame[1] for frame in bass.frames) > 0.8
    assert max(frame[2] for frame in bass.frames) < 0.05
    assert max(frame[2] for frame in voice.frames) > 0.8
    assert max(frame[1] for frame in voice.frames) < 0.05


def test_audio_reactive_analysis_returns_zero_features_for_silence(tmp_path):
    source = tmp_path / "silence.wav"
    _write_stereo_tone(source, None)

    result = analyze_audio_file(source)

    assert result.frames
    assert all(value == 0.0 for frame in result.frames for value in frame)


def test_audio_reactive_analysis_rejects_invalid_wav_and_duration(tmp_path):
    mono_path = tmp_path / "mono.wav"
    with wave.open(str(mono_path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(48_000)
        output.writeframes(np.zeros(48_000, dtype="<i2").tobytes())

    with pytest.raises(AudioReactiveError, match="PCM16ステレオ"):
        analyze_audio_file(mono_path)
    stereo_path = tmp_path / "stereo.wav"
    _write_stereo_tone(stereo_path, 440.0, duration=1.0)
    with pytest.raises(AudioReactiveError, match="最大"):
        analyze_audio_file(stereo_path, max_duration_seconds=0.5)


def test_audio_reactive_analysis_rejects_missing_file_and_invalid_fps(tmp_path):
    with pytest.raises(AudioReactiveError, match="見つかりません"):
        analyze_audio_file(tmp_path / "missing.wav")
    source = tmp_path / "tone.wav"
    _write_stereo_tone(source, 440.0)
    with pytest.raises(AudioReactiveError, match="8〜120fps"):
        analyze_audio_file(source, frame_rate=240.0)


def test_feature_expression_is_bounded_and_uses_escaped_ffmpeg_commas():
    frames = tuple(
        (
            min(1.0, index / 60.0),
            0.5 + 0.5 * np.sin(index / 4.0),
            0.25 + 0.25 * np.sin(index / 7.0),
            0.1,
        )
        for index in range(1800)
    )
    from audio_reactive import AudioReactiveAnalysis

    analysis = AudioReactiveAnalysis(30.0, 60.0, frames)
    expression = feature_expression(analysis, 1)

    assert "if(lt(t\\," in expression
    assert len(expression) < 100_000


def test_reactive_filter_combines_beat_bass_vocal_and_flash_envelopes():
    from audio_reactive import AudioReactiveAnalysis

    analysis = AudioReactiveAnalysis(
        30.0,
        2.0,
        tuple((0.45, 0.7, 0.8, 0.2) for _ in range(60)),
    )
    config = audio_reactive_preset_config("balanced")
    graph_filter = build_reactive_filter(
        1280,
        720,
        config,
        analysis,
        {"bpm": 120.0, "offset_seconds": 0.25},
    )

    assert "scale=" in graph_filter
    assert "crop=w=1280:h=720" in graph_filter
    assert "eq=brightness=" in graph_filter
    assert "cos(2*PI*(t-0.250000)*120.000000/60)" in graph_filter
    assert audio_reactive_preset_config("off")["enabled"] is False


def test_reactive_filter_rejects_unsafe_intensity_values():
    from audio_reactive import AudioReactiveAnalysis

    analysis = AudioReactiveAnalysis(30.0, 1.0, ((0.5, 0.5, 0.5, 0.5),))
    config = audio_reactive_preset_config("balanced")
    config["shake_pixels"] = 1000.0

    with pytest.raises(AudioReactiveError, match="上限"):
        build_reactive_filter(1280, 720, config, analysis)

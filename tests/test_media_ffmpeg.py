from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

import media_ffmpeg
from media_ffmpeg import (
    MediaToolError,
    decode_audio_clip_to_f32le,
    find_ffmpeg_executable,
    mux_audio_into_video,
    probe_media_duration,
)


def test_find_ffmpeg_executable_accepts_explicit_file(tmp_path, monkeypatch):
    executable = tmp_path / ("ffmpeg.exe" if media_ffmpeg.os.name == "nt" else "ffmpeg")
    executable.write_bytes(b"fake ffmpeg")
    monkeypatch.setattr(media_ffmpeg.shutil, "which", lambda _name: None)

    assert find_ffmpeg_executable(executable) == str(executable.resolve())


def test_find_ffmpeg_executable_reports_missing_runtime(monkeypatch):
    monkeypatch.delenv("FFMPEG_BINARY", raising=False)
    monkeypatch.setattr(media_ffmpeg.shutil, "which", lambda _name: None)
    monkeypatch.setattr(media_ffmpeg, "find_runtime_file", lambda *args, **kwargs: None)
    # The application also checks bundled and well-known Homebrew locations.
    # Mask all filesystem hits so this test stays independent of the CI host.
    monkeypatch.setattr(media_ffmpeg.Path, "is_file", lambda _path: False)

    with pytest.raises(MediaToolError, match="FFMPEG_BINARY"):
        find_ffmpeg_executable()


def test_decode_audio_clip_to_f32le_invokes_ffmpeg_with_segment_and_pcm_settings(
    tmp_path, monkeypatch
):
    executable = tmp_path / "ffmpeg"
    executable.write_bytes(b"fake")
    source = tmp_path / "voice.mp3"
    source.write_bytes(b"compressed data")
    decoded = tmp_path / "voice.f32le"
    expected = np.asarray([0.1, -0.1, 0.25, -0.25], dtype="<f4").tobytes()
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        Path(command[-1]).write_bytes(expected)
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(media_ffmpeg.subprocess, "run", fake_run)
    result = decode_audio_clip_to_f32le(
        source,
        decoded,
        source_in=1.25,
        duration=2.5,
        sample_rate=48_000,
        ffmpeg_path=executable,
    )

    command = captured["command"]
    assert result == decoded.resolve()
    assert command[command.index("-ss") + 1] == "1.250000000"
    assert command[command.index("-t") + 1] == "2.500000000"
    assert command[command.index("-ac") + 1] == "2"
    assert command[command.index("-ar") + 1] == "48000"
    assert command[command.index("-f") + 1] == "f32le"
    assert decoded.read_bytes() == expected


def test_decode_audio_clip_rejects_failed_ffmpeg_process(tmp_path, monkeypatch):
    executable = tmp_path / "ffmpeg"
    executable.write_bytes(b"fake")
    source = tmp_path / "bad.flac"
    source.write_bytes(b"invalid")
    monkeypatch.setattr(
        media_ffmpeg.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, stdout="", stderr="unsupported input"
        ),
    )

    with pytest.raises(MediaToolError, match="unsupported input"):
        decode_audio_clip_to_f32le(
            source,
            tmp_path / "bad.f32le",
            source_in=0.0,
            duration=1.0,
            sample_rate=48_000,
            ffmpeg_path=executable,
        )


def test_mux_audio_into_video_copies_video_and_encodes_aac_atomically(
    tmp_path, monkeypatch
):
    executable = tmp_path / "ffmpeg"
    executable.write_bytes(b"fake")
    video = tmp_path / "composed.mp4"
    audio = tmp_path / "mix.wav"
    output = tmp_path / "final.mp4"
    video.write_bytes(b"video source")
    audio.write_bytes(b"audio source")
    command_seen = {}

    def fake_run(command, **kwargs):
        command_seen["command"] = command
        Path(command[-1]).write_bytes(b"final mp4 bytes")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(media_ffmpeg.subprocess, "run", fake_run)
    result = mux_audio_into_video(
        video, audio, output, ffmpeg_path=executable, audio_bitrate="256k"
    )

    command = command_seen["command"]
    assert result.output_path == output.resolve()
    assert result.video_codec_mode == "copy"
    assert result.audio_codec == "aac"
    assert command[command.index("-c:v") + 1] == "copy"
    assert command[command.index("-c:a") + 1] == "aac"
    assert command[command.index("-b:a") + 1] == "256k"
    assert "-shortest" in command
    assert output.read_bytes() == b"final mp4 bytes"
    assert video.read_bytes() == b"video source"
    assert audio.read_bytes() == b"audio source"


def test_mux_failure_preserves_existing_output_and_inputs(tmp_path, monkeypatch):
    executable = tmp_path / "ffmpeg"
    executable.write_bytes(b"fake")
    video = tmp_path / "video.mp4"
    audio = tmp_path / "mix.wav"
    output = tmp_path / "existing.mp4"
    video.write_bytes(b"original video")
    audio.write_bytes(b"original audio")
    output.write_bytes(b"old final")
    monkeypatch.setattr(
        media_ffmpeg.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, stdout="", stderr="codec not supported"
        ),
    )

    with pytest.raises(MediaToolError, match="codec not supported"):
        mux_audio_into_video(video, audio, output, ffmpeg_path=executable)

    assert output.read_bytes() == b"old final"
    assert video.read_bytes() == b"original video"
    assert audio.read_bytes() == b"original audio"
    assert not list(tmp_path.glob(".existing.*.tmp.mp4"))


def test_mux_rejects_output_same_as_video_or_non_mp4(tmp_path):
    executable = tmp_path / "ffmpeg"
    executable.write_bytes(b"fake")
    video = tmp_path / "video.mp4"
    audio = tmp_path / "audio.wav"
    video.write_bytes(b"video")
    audio.write_bytes(b"audio")

    with pytest.raises(MediaToolError, match="上書き"):
        mux_audio_into_video(video, audio, video, ffmpeg_path=executable)
    with pytest.raises(MediaToolError, match=".mp4"):
        mux_audio_into_video(video, audio, tmp_path / "final.mov", ffmpeg_path=executable)



def test_find_ffprobe_executable_prefers_sibling_of_ffmpeg(tmp_path, monkeypatch):
    ffmpeg = tmp_path / ("ffmpeg.exe" if media_ffmpeg.os.name == "nt" else "ffmpeg")
    ffprobe = tmp_path / ("ffprobe.exe" if media_ffmpeg.os.name == "nt" else "ffprobe")
    ffmpeg.write_bytes(b"fake ffmpeg")
    ffprobe.write_bytes(b"fake ffprobe")
    monkeypatch.setattr(media_ffmpeg.shutil, "which", lambda _name: None)

    assert media_ffmpeg.find_ffprobe_executable(ffmpeg_path=ffmpeg) == str(ffprobe.resolve())


def test_probe_video_dimensions_parses_ffprobe_json(tmp_path, monkeypatch):
    ffprobe = tmp_path / "ffprobe"
    ffprobe.write_bytes(b"fake")
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return subprocess.CompletedProcess(
            command, 0, stdout='{"streams":[{"width":1280,"height":720}]}', stderr=""
        )

    monkeypatch.setattr(media_ffmpeg.subprocess, "run", fake_run)
    monkeypatch.setattr(
        media_ffmpeg,
        "find_ffprobe_executable",
        lambda _path=None, ffmpeg_path=None: str(ffprobe),
    )

    assert media_ffmpeg.probe_video_dimensions(source) == (1280, 720)
    assert captured["command"][captured["command"].index("-select_streams") + 1] == "v:0"


def test_probe_video_dimensions_rejects_invalid_metadata(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr(
        media_ffmpeg,
        "find_ffprobe_executable",
        lambda _path=None, ffmpeg_path=None: "ffprobe",
    )
    monkeypatch.setattr(
        media_ffmpeg.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, stdout='{"streams":[{"width":0,"height":720}]}', stderr=""
        ),
    )

    with pytest.raises(MediaToolError, match="解像度"):
        media_ffmpeg.probe_video_dimensions(source)


def test_probe_media_duration_prefers_container_duration(tmp_path, monkeypatch):
    ffprobe = tmp_path / "ffprobe"
    ffprobe.write_bytes(b"fake")
    source = tmp_path / "scene.mp4"
    source.write_bytes(b"media")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(
            command,
            0,
            stdout='{"format":{"duration":"12.75"},"streams":[{"duration":"10.0"}]}',
            stderr="",
        )

    monkeypatch.setattr(media_ffmpeg.subprocess, "run", fake_run)
    monkeypatch.setattr(
        media_ffmpeg,
        "find_ffprobe_executable",
        lambda _path=None, ffmpeg_path=None: str(ffprobe),
    )

    assert probe_media_duration(source) == 12.75
    assert captured["command"][captured["command"].index("-show_entries") + 1] == (
        "format=duration:stream=duration"
    )
    assert captured["kwargs"]["timeout"] == 15


def test_probe_media_duration_falls_back_to_longest_stream(tmp_path, monkeypatch):
    source = tmp_path / "audio.m4a"
    source.write_bytes(b"media")
    monkeypatch.setattr(
        media_ffmpeg,
        "find_ffprobe_executable",
        lambda _path=None, ffmpeg_path=None: "ffprobe",
    )
    monkeypatch.setattr(
        media_ffmpeg.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command,
            0,
            stdout='{"format":{"duration":"N/A"},"streams":[{"duration":"4.2"},{"duration":"7.5"},{"duration":"N/A"}]}',
            stderr="",
        ),
    )

    assert probe_media_duration(source) == 7.5


def test_probe_media_duration_rejects_missing_or_invalid_metadata(tmp_path, monkeypatch):
    source = tmp_path / "broken.webm"
    source.write_bytes(b"media")
    monkeypatch.setattr(
        media_ffmpeg,
        "find_ffprobe_executable",
        lambda _path=None, ffmpeg_path=None: "ffprobe",
    )

    for output in (
        '{"format":{"duration":"N/A"},"streams":[]}',
        '{"format":{"duration":"NaN"},"streams":[{"duration":"-1"}]}',
        "[]",
        "not json",
    ):
        monkeypatch.setattr(
            media_ffmpeg.subprocess,
            "run",
            lambda command, **kwargs: subprocess.CompletedProcess(
                command, 0, stdout=output, stderr=""
            ),
        )
        with pytest.raises(MediaToolError, match="長さ"):
            probe_media_duration(source)


def test_probe_media_duration_reports_ffprobe_errors(tmp_path, monkeypatch):
    source = tmp_path / "bad.mp3"
    source.write_bytes(b"media")
    monkeypatch.setattr(
        media_ffmpeg,
        "find_ffprobe_executable",
        lambda _path=None, ffmpeg_path=None: "ffprobe",
    )
    monkeypatch.setattr(
        media_ffmpeg.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, stdout="", stderr="invalid data",
        ),
    )

    with pytest.raises(MediaToolError, match="invalid data"):
        probe_media_duration(source)

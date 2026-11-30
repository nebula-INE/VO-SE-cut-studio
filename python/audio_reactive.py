"""Audio-band analysis and deterministic FFmpeg expressions for reactive exports."""
from __future__ import annotations

import math
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np


class AudioReactiveError(ValueError):
    """Raised when a timeline mix cannot be analyzed for reactive effects."""


@dataclass(frozen=True)
class AudioReactiveAnalysis:
    """Normalized per-frame RMS, bass, voice-band, and treble energy."""

    frame_rate: float
    duration_seconds: float
    # Each frame is (rms, bass, voice, treble), normalized to [0, 1].
    frames: tuple[tuple[float, float, float, float], ...]


_AUDIO_REACTIVE_PRESETS = {
    "off": {
        "enabled": False, "preset": "off", "beat_zoom": 0.0, "bass_zoom": 0.0,
        "shake_pixels": 0.0, "vocal_glow": 0.0, "flash": 0.0,
    },
    "subtle": {
        "enabled": True, "preset": "subtle", "beat_zoom": 0.025, "bass_zoom": 0.012,
        "shake_pixels": 3.0, "vocal_glow": 0.045, "flash": 0.025,
    },
    "balanced": {
        "enabled": True, "preset": "balanced", "beat_zoom": 0.05, "bass_zoom": 0.025,
        "shake_pixels": 7.0, "vocal_glow": 0.09, "flash": 0.05,
    },
    "intense": {
        "enabled": True, "preset": "intense", "beat_zoom": 0.085, "bass_zoom": 0.04,
        "shake_pixels": 13.0, "vocal_glow": 0.15, "flash": 0.09,
    },
}


def audio_reactive_preset_config(preset: str) -> dict[str, float | str | bool]:
    """Return a fresh, bounded configuration for a named intensity preset."""
    key = str(preset).strip().lower()
    if key not in _AUDIO_REACTIVE_PRESETS:
        raise AudioReactiveError(f"未対応の音声リアクティブプリセットです: {preset}")
    return dict(_AUDIO_REACTIVE_PRESETS[key])


def _normalize_band(values: np.ndarray) -> np.ndarray:
    values = np.maximum(np.asarray(values, dtype=np.float64), 0.0)
    if values.size == 0:
        return values.astype(np.float32)
    reference = float(np.percentile(values, 95))
    if not math.isfinite(reference) or reference <= 1e-10:
        return np.zeros(values.shape, dtype=np.float32)
    floor = min(float(np.percentile(values, 15)), reference * 0.5)
    scale = max(reference - floor, reference * 0.2, 1e-10)
    normalized = np.clip((values - floor) / scale, 0.0, 1.0)
    if normalized.size >= 3:
        padded = np.pad(normalized, (1, 1), mode="edge")
        normalized = padded[:-2] * 0.25 + padded[1:-1] * 0.5 + padded[2:] * 0.25
    return normalized.astype(np.float32)


def analyze_audio_file(
    path: str | Path,
    *,
    frame_rate: float = 30.0,
    max_duration_seconds: float = 3600.0,
) -> AudioReactiveAnalysis:
    """Analyze a rendered PCM16 stereo timeline mix using bounded FFT windows.

    Input is expected to be the application's own 48kHz PCM16 mixdown. The
    reader streams overlapping windows; it never loads the complete song into
    memory. The resulting features align to timeline frame times.
    """
    source = Path(path).expanduser()
    try:
        fps = float(frame_rate)
        limit = float(max_duration_seconds)
    except (TypeError, ValueError) as exc:
        raise AudioReactiveError("解析フレームレートまたは時間上限が不正です") from exc
    if not math.isfinite(fps) or not 8.0 <= fps <= 120.0:
        raise AudioReactiveError("音声リアクティブ解析は8〜120fpsに対応しています")
    if not math.isfinite(limit) or not 0.1 <= limit <= 3600.0:
        raise AudioReactiveError("音声リアクティブ解析の時間上限が不正です")
    if not source.is_file():
        raise AudioReactiveError(f"解析する音声ミックスが見つかりません: {source}")

    try:
        reader = wave.open(str(source), "rb")
    except (OSError, EOFError, wave.Error) as exc:
        raise AudioReactiveError(f"音声ミックスを読み込めません: {exc}") from exc

    try:
        channels = reader.getnchannels()
        width = reader.getsampwidth()
        sample_rate = reader.getframerate()
        frame_count = reader.getnframes()
        if reader.getcomptype() != "NONE" or channels != 2 or width != 2:
            raise AudioReactiveError("音声解析には非圧縮PCM16ステレオWAVが必要です")
        if not 8000 <= sample_rate <= 192000 or frame_count <= 0:
            raise AudioReactiveError("音声ミックスのサンプルレートまたは長さが不正です")
        duration = frame_count / sample_rate
        if duration > limit + 1e-6:
            raise AudioReactiveError(
                f"音声リアクティブ解析は最大{limit:g}秒です（対象: {duration:.1f}秒）"
            )

        hop = max(1, int(round(sample_rate / fps)))
        target_frames = max(1, int(math.ceil(frame_count / hop)))
        fft_size = 1 << max(12, min(14, int(math.ceil(math.log2(sample_rate * 0.17)))))
        half = fft_size // 2
        window = np.hanning(fft_size).astype(np.float32)
        window_power = max(float(np.sum(window * window)), 1e-12)
        frequencies = np.fft.rfftfreq(fft_size, 1.0 / sample_rate)
        bass_mask = (frequencies >= 40.0) & (frequencies < 180.0)
        voice_mask = (frequencies >= 250.0) & (frequencies < 3500.0)
        treble_mask = (frequencies >= 3500.0) & (frequencies < min(12000.0, sample_rate * 0.48))
        if not bass_mask.any() or not voice_mask.any() or not treble_mask.any():
            raise AudioReactiveError("音声サンプルレートが周波数解析に不足しています")

        raw_features = np.zeros((target_frames, 4), dtype=np.float32)
        if hop < fft_size:
            rolling = np.zeros((fft_size, 2), dtype=np.float32)
            initial = np.frombuffer(reader.readframes(half), dtype="<i2").astype(np.float32)
            initial = initial.reshape(-1, 2) / 32768.0
            rolling[half:half + len(initial)] = initial
            for index in range(target_frames):
                mono = (rolling[:, 0] + rolling[:, 1]) * 0.5
                raw_features[index] = _measure_window(
                    mono, window, window_power, bass_mask, voice_mask, treble_mask
                )
                if index + 1 < target_frames:
                    rolling[:-hop] = rolling[hop:]
                    chunk = np.frombuffer(reader.readframes(hop), dtype="<i2").astype(np.float32)
                    chunk = chunk.reshape(-1, 2) / 32768.0
                    rolling[-hop:] = 0.0
                    if len(chunk):
                        rolling[-len(chunk):] = chunk
        else:
            for index in range(target_frames):
                center = index * hop
                start = max(0, center - half)
                reader.setpos(min(start, max(0, frame_count - 1)))
                chunk = np.frombuffer(reader.readframes(fft_size), dtype="<i2").astype(np.float32)
                chunk = chunk.reshape(-1, 2) / 32768.0
                frame = np.zeros((fft_size, 2), dtype=np.float32)
                frame[:len(chunk)] = chunk
                mono = (frame[:, 0] + frame[:, 1]) * 0.5
                raw_features[index] = _measure_window(
                    mono, window, window_power, bass_mask, voice_mask, treble_mask
                )
    except (OSError, EOFError, wave.Error, ValueError) as exc:
        if isinstance(exc, AudioReactiveError):
            raise
        raise AudioReactiveError(f"音声ミックスの解析に失敗しました: {exc}") from exc
    finally:
        reader.close()

    normalized = np.column_stack([
        _normalize_band(raw_features[:, index]) for index in range(4)
    ])
    # Normalize each band for dynamics, but suppress spectral leakage where
    # that band's absolute energy is negligible compared with the full mix.
    rms_reference = np.maximum(raw_features[:, 0], 1e-8)
    for index in range(1, 4):
        relative_energy = raw_features[:, index] / rms_reference
        presence = np.clip((relative_energy - 0.008) / 0.027, 0.0, 1.0)
        normalized[:, index] *= presence.astype(np.float32)
    frames = tuple(tuple(float(value) for value in row) for row in normalized)
    return AudioReactiveAnalysis(fps, duration, frames)


def _measure_window(
    mono: np.ndarray,
    window: np.ndarray,
    window_power: float,
    bass_mask: np.ndarray,
    voice_mask: np.ndarray,
    treble_mask: np.ndarray,
) -> tuple[float, float, float, float]:
    mono = mono.astype(np.float32, copy=False)
    rms = float(np.sqrt(np.mean(mono * mono))) if mono.size else 0.0
    spectrum = (
        np.abs(np.fft.rfft(mono * window)) ** 2
        / (window.size * window_power)
    )
    def band(mask: np.ndarray) -> float:
        return float(np.sqrt(np.mean(spectrum[mask]))) if mask.any() else 0.0
    return rms, band(bass_mask), band(voice_mask), band(treble_mask)


def _rdp(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Iterative Ramer-Douglas-Peucker simplification for a feature curve."""
    if len(points) <= 2:
        return points
    keep = {0, len(points) - 1}
    pending = [(0, len(points) - 1)]
    while pending:
        start, end = pending.pop()
        x0, y0 = points[start]
        x1, y1 = points[end]
        span = x1 - x0
        maximum = -1.0
        selected = None
        for index in range(start + 1, end):
            x, y = points[index]
            expected = y0 if span <= 1e-12 else y0 + (y1 - y0) * ((x - x0) / span)
            error = abs(y - expected)
            if error > maximum:
                maximum = error
                selected = index
        if selected is not None and maximum > tolerance:
            keep.add(selected)
            pending.append((start, selected))
            pending.append((selected, end))
    return [points[index] for index in sorted(keep)]


def feature_expression(
    analysis: AudioReactiveAnalysis,
    feature_index: int,
    *,
    max_points: int = 900,
) -> str:
    """Build a compact, frame-evaluated FFmpeg expression for one audio band."""
    if feature_index not in range(4):
        raise AudioReactiveError("未知の音声特徴量です")
    if not analysis.frames:
        return "0"
    stride = max(1, int(round(analysis.frame_rate / 12.0)))
    points = [
        (index / analysis.frame_rate, analysis.frames[index][feature_index])
        for index in range(0, len(analysis.frames), stride)
    ]
    # Bound simplification work for hour-long timelines while retaining the
    # local extrema from each bucket.
    if len(points) > 6000:
        bucket = int(math.ceil(len(points) / 6000))
        reduced: list[tuple[float, float]] = []
        for start in range(0, len(points), bucket):
            group = points[start:start + bucket]
            if not group:
                continue
            reduced.append(min(group, key=lambda item: item[1]))
            maximum = max(group, key=lambda item: item[1])
            if maximum != reduced[-1]:
                reduced.append(maximum)
        points = sorted(set(reduced), key=lambda item: item[0])
    final_time = (len(analysis.frames) - 1) / analysis.frame_rate
    if points[-1][0] < final_time:
        points.append((final_time, analysis.frames[-1][feature_index]))
    points = _rdp(points, 0.035)
    if len(points) > max_points:
        indices = np.linspace(0, len(points) - 1, max_points).round().astype(int)
        points = [points[index] for index in sorted(set(indices.tolist()))]
    expression = f"{points[-1][1]:.5f}"
    for index in range(len(points) - 2, -1, -1):
        start_time, start_value = points[index]
        end_time, end_value = points[index + 1]
        slope = (end_value - start_value) / max(end_time - start_time, 1e-9)
        segment = (
            f"{start_value:.5f}+(t-{start_time:.6f})*{slope:.6f}"
        )
        expression = (
            f"if(lt(t\\,{end_time:.6f})\\,{segment}\\,{expression})"
        )
    return expression


def build_reactive_filter(
    width: int,
    height: int,
    config: dict,
    analysis: AudioReactiveAnalysis,
    beat_grid: dict | None = None,
) -> str:
    """Return a deterministic global video filter driven by audio and beat data."""
    if not isinstance(config, dict) or not config.get("enabled", False):
        raise AudioReactiveError("音声リアクティブ演出が有効ではありません")
    if width < 2 or height < 2 or not analysis.frames:
        raise AudioReactiveError("音声リアクティブ演出に必要な映像・音声データがありません")
    expected = {"beat_zoom", "bass_zoom", "shake_pixels", "vocal_glow", "flash"}
    values: dict[str, float] = {}
    for key in expected:
        try:
            value = float(config[key])
        except (KeyError, TypeError, ValueError) as exc:
            raise AudioReactiveError(f"演出設定 {key} が不正です") from exc
        if not math.isfinite(value) or value < 0.0:
            raise AudioReactiveError(f"演出設定 {key} は0以上の有限値にしてください")
        values[key] = value
    if values["beat_zoom"] > 0.15 or values["bass_zoom"] > 0.1:
        raise AudioReactiveError("ズーム演出の強度が上限を超えています")
    if values["shake_pixels"] > 20.0 or values["vocal_glow"] > 0.25 or values["flash"] > 0.2:
        raise AudioReactiveError("音声リアクティブ演出の強度が上限を超えています")

    rms = feature_expression(analysis, 0)
    bass = feature_expression(analysis, 1)
    voice = feature_expression(analysis, 2)
    beat = bass
    if isinstance(beat_grid, dict):
        try:
            bpm = float(beat_grid.get("bpm"))
            offset = float(beat_grid.get("offset_seconds", 0.0))
        except (TypeError, ValueError):
            bpm = offset = float("nan")
        if math.isfinite(bpm) and 40.0 <= bpm <= 240.0 and math.isfinite(offset):
            beat = (
                f"if(gte(t\\,{offset:.6f})\\,"
                f"pow(max(0\\,cos(2*PI*(t-{offset:.6f})*{bpm:.6f}/60))\\,12)\\,0)"
            )

    shake = values["shake_pixels"]
    base_zoom = max(0.035, shake / max(2.0, min(width, height)) * 2.5)
    zoom = (
        f"({base_zoom:.5f}+({beat})*{values['beat_zoom']:.5f}"
        f"+({bass})*{values['bass_zoom']:.5f})"
    )
    scale_width = f"trunc(iw*(1+{zoom})/2)*2"
    scale_height = f"trunc(ih*(1+{zoom})/2)*2"
    shift_x = f"({bass})*{shake:.4f}*sin(2*PI*17*t)"
    shift_y = f"({bass})*{shake * 0.65:.4f}*cos(2*PI*13*t)"
    crop_x = f"max(0\\,min(iw-ow\\,(iw-ow)/2+{shift_x}))"
    crop_y = f"max(0\\,min(ih-oh\\,(ih-oh)/2+{shift_y}))"
    brightness = (
        f"min(0.28\\,({voice})*{values['vocal_glow']:.5f}"
        f"+({rms})*{values['flash']:.5f})"
    )
    saturation = f"1+({voice})*{values['vocal_glow'] * 1.8:.5f}"
    return (
        f"scale=w='{scale_width}':h='{scale_height}':eval=frame,"
        f"crop=w={width}:h={height}:x='{crop_x}':y='{crop_y}':eval=frame,"
        f"eq=brightness='{brightness}':saturation='{saturation}':eval=frame"
    )

"""Timeline-positioned automatic lip-sync for character previews."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from lipsync import LipSyncFrame, mouth_openness_at, vowels_at
from timeline_audio import active_audio_clips, clip_volume_at
from timeline_model import TimelineClip, TimelineModel


def voice_clips_for_character(
    model: TimelineModel,
    character_clip: TimelineClip,
    voice_clips: Sequence[TimelineClip],
) -> list[TimelineClip]:
    """Assign voice clips to a character track without mixing different actors.

    A single voice track remains shared for backward compatibility. When a
    project has multiple character tracks and multiple Voice-bearing Audio
    tracks, track order pairs character 1 with voice track 1, and so on. Hidden,
    muted, and disabled tracks retain their slot so other actors never shift.
    """
    # Track positions are stable slots: hidden, muted, or currently disabled
    # tracks must not shift another actor onto a different voice track.
    character_tracks = [
        track
        for track in model.tracks
        if track.kind in {"overlay", "other"}
        and any(
            clip.kind == "character" and clip.track_id == track.id
            for clip in model.clips
        )
    ]
    voice_tracks = [
        track
        for track in model.tracks
        if track.kind == "audio"
        and any(
            clip.kind == "voice" and clip.track_id == track.id
            for clip in model.clips
        )
    ]
    # Preserve existing projects that use one shared voice track for multiple
    # character tracks, as well as the single-character workflow.
    if len(character_tracks) <= 1 or len(voice_tracks) <= 1:
        return list(voice_clips)

    character_index = next(
        (index for index, track in enumerate(character_tracks)
         if track.id == character_clip.track_id),
        None,
    )
    if character_index is None or character_index >= len(voice_tracks):
        return []
    voice_track_id = voice_tracks[character_index].id
    return [clip for clip in voice_clips if clip.track_id == voice_track_id]



def bake_voice_clip_motion_keyframes(
    model: TimelineModel,
    voice_clip: TimelineClip,
    frames: Sequence[LipSyncFrame],
    *,
    fps: float | None = None,
) -> list[dict[str, Any]]:
    """Bake one Voice clip's analyzed mouth curve into portable motion keyframes.

    The generated take is clip-local (starts at zero), follows the Voice clip's
    source-in offset, and includes the same volume/fade envelope used by the
    timeline preview. The final keyframe is pinned to the clip duration so the
    motion asset has an exact, reusable endpoint.
    """
    if voice_clip.kind != "voice":
        raise ValueError("リップシンクを書き出すにはVoiceクリップを選択してください")
    track = model.get_track(voice_clip.track_id)
    if track is None or track.kind != "audio":
        raise ValueError("VoiceクリップがAudioトラックにありません")
    if not frames:
        raise ValueError("音声解析フレームがありません")

    try:
        frame_rate = float(model.frame_rate if fps is None else fps)
        duration = float(voice_clip.duration)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("フレームレートまたはクリップ長が不正です") from exc
    if not math.isfinite(frame_rate) or frame_rate <= 0.0:
        raise ValueError("フレームレートは0より大きい有限値にしてください")
    if not math.isfinite(duration) or duration <= 0.0:
        raise ValueError("Voiceクリップの長さが不正です")

    frame_count = max(1, int(math.ceil(duration * frame_rate)))
    if frame_count > 100_000:
        raise ValueError("リップシンクMotionが長すぎます。Voiceクリップを分割してください")
    sample_times = [min(index / frame_rate, duration) for index in range(frame_count + 1)]
    if sample_times[-1] < duration:
        sample_times.append(duration)

    keyframes: list[dict[str, Any]] = []
    for local_time in sample_times:
        timeline_time = voice_clip.start + local_time
        source_time = voice_clip.source_time_at(timeline_time)
        gain = clip_volume_at(voice_clip, timeline_time)
        openness = min(
            1.0,
            max(0.0, mouth_openness_at(frames, source_time) * gain),
        )
        weights: dict[str, float] = {}
        for name, raw_weight in vowels_at(frames, source_time).items():
            try:
                weight = float(raw_weight) * gain
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(weight):
                weight = min(1.0, max(0.0, weight))
                if weight > 0.00001:
                    weights[str(name)] = weight

        total = sum(weights.values())
        if total > openness and total > 0.0:
            factor = openness / total
            weights = {name: weight * factor for name, weight in weights.items()}

        item: dict[str, Any] = {
            "time": round(local_time, 6),
            "mouth_openness": round(openness, 5),
        }
        if weights:
            item["vowels"] = {
                name: round(weight, 5) for name, weight in weights.items()
            }
        keyframes.append(item)
    return keyframes


def timeline_lipsync_state(
    model: TimelineModel,
    timeline_seconds: float,
    frames_by_clip: Mapping[str, Sequence[LipSyncFrame]],
    *,
    character_track_id: str | None = None,
) -> dict[str, Any] | None:
    """Return lip-sync for an active character using the timeline audio clock.

    Voice source offsets, fades, gain, muted tracks, and clip boundaries all use
    the same timeline model as audio preview. Concurrent voices use the
    strongest effective mouth signal so vowel weights remain coherent.
    """
    try:
        position = float(timeline_seconds)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(position) or position < 0.0:
        return None

    active_character = next(
        (
            clip for clip in model.clips
            if clip.kind == "character"
            and clip.enabled
            and clip.start <= position < clip.end
            and (character_track_id is None or clip.track_id == character_track_id)
            and (track := model.get_track(clip.track_id)) is not None
            and track.kind in {"overlay", "other"}
            and track.visible
            and not track.muted
        ),
        None,
    )
    if active_character is None:
        return None

    active_voices = [
        clip for clip, _track in active_audio_clips(model, position)
        if clip.kind == "voice"
    ]
    if character_track_id is not None:
        active_voices = voice_clips_for_character(
            model, active_character, active_voices
        )

    candidates: list[tuple[float, dict[str, float]]] = []
    for clip in active_voices:
        frames = frames_by_clip.get(clip.id)
        if not frames:
            continue
        local_time = clip.source_time_at(position)
        gain = clip_volume_at(clip, position)
        openness = min(1.0, max(0.0, mouth_openness_at(frames, local_time) * gain))
        vowels = {
            name: min(1.0, max(0.0, float(weight) * gain))
            for name, weight in vowels_at(frames, local_time).items()
            if math.isfinite(float(weight))
        }
        total = sum(vowels.values())
        if total > openness and total > 0.0:
            factor = openness / total
            vowels = {name: weight * factor for name, weight in vowels.items()}
        candidates.append((openness, vowels))

    if not candidates:
        return {"mouth_openness": 0.0, "vowels": {}}
    openness, vowels = max(candidates, key=lambda item: item[0])
    return {"mouth_openness": openness, "vowels": vowels}
